"""On-disk user progress (v2 full recipe snapshot)."""

from __future__ import annotations

import copy

import pytest

from cooking_agent import persistence, recipe_store, session_store
from cooking_agent.recipe_catalog import catalog_recipe_as_payload_dict, load_catalog
from cooking_agent.recipe_schema import RecipePayload


@pytest.fixture(autouse=True)
def _clear_sessions():
    session_store.clear_all_sessions_for_tests()
    yield
    session_store.clear_all_sessions_for_tests()


def test_merge_v2_restores_switched_recipe(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("COOKING_PERSIST_DIR", str(tmp_path))
    catalog = load_catalog(force=True)
    sea = catalog["海鲜饭"]
    payload = catalog_recipe_as_payload_dict("海鲜饭")
    assert payload
    recipe_store.set_recipe(RecipePayload.model_validate(payload))
    state = dict(recipe_store.new_session_state())
    state.update(copy.deepcopy(sea))
    state["current_step_index"] = 2
    persistence.save_progress("persist-user-1", state)

    base = recipe_store.new_session_state()
    loaded = persistence.load_progress("persist-user-1")
    assert loaded is not None
    persistence.merge_saved_into_session_base(base, loaded)
    assert base["recipe_title"] == "海鲜饭"
    assert base["current_step_index"] == 2
    assert base["step_labels"][2] == "下米与高汤调味"


def test_ensure_session_applies_v2_after_bind(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("COOKING_PERSIST_DIR", str(tmp_path))
    catalog = load_catalog(force=True)
    sea = catalog["海鲜饭"]
    payload = catalog_recipe_as_payload_dict("海鲜饭")
    assert payload
    recipe_store.set_recipe(RecipePayload.model_validate(payload))
    state = dict(recipe_store.new_session_state())
    state.update(copy.deepcopy(sea))
    state["current_step_index"] = 1
    persistence.save_progress("persist-user-2", state)

    session_store.bind_webrtc_to_user("webrtc-persist-2", "persist-user-2")
    snap = session_store.ensure_session("webrtc-persist-2")
    assert snap["recipe_title"] == "海鲜饭"
    assert int(snap["current_step_index"] or 0) == 1


def test_v2_skipped_when_saved_recipe_differs_from_template(
    monkeypatch, tmp_path,
) -> None:
    """Web UI applied a new template; do not pull the previous dish from disk."""
    monkeypatch.setenv("COOKING_PERSIST_DIR", str(tmp_path))
    catalog = load_catalog(force=True)
    sea = catalog["海鲜饭"]
    state = dict(recipe_store.new_session_state())
    state.update(copy.deepcopy(sea))
    state["current_step_index"] = 2
    persistence.save_progress("persist-user-mismatch", state)

    recipe_store.reset_to_builtin_demo()
    base = recipe_store.new_session_state()
    assert base.get("recipe_title") == "番茄炒蛋"
    loaded = persistence.load_progress("persist-user-mismatch")
    assert loaded is not None
    persistence.merge_saved_into_session_base(base, loaded)
    assert base["recipe_title"] == "番茄炒蛋"
    assert int(base.get("current_step_index") or 0) == 0


def test_legacy_v1_only_restores_step_when_title_matches_template(
    monkeypatch, tmp_path
) -> None:
    recipe_store.reset_to_builtin_demo()
    monkeypatch.setenv("COOKING_PERSIST_DIR", str(tmp_path))
    path = tmp_path / "legacy.json"
    path.write_text(
        '{"recipe_title": "番茄炒蛋", "current_step_index": 2, "step_count": 4}',
        encoding="utf-8",
    )
    # Point persistence at our hand-written legacy file name
    user_id = "legacy-u"
    real_path = persistence._safe_user_file(user_id)
    assert real_path is not None
    import shutil

    shutil.copy(path, real_path)

    base = recipe_store.new_session_state()
    assert base.get("recipe_title") == "番茄炒蛋"
    loaded = persistence.load_progress(user_id)
    persistence.merge_saved_into_session_base(base, loaded)
    assert int(base.get("current_step_index") or 0) == 2
