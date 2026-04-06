"""Recipe library file CRUD (isolated COOKING_RECIPES_DIR)."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from cooking_agent.recipe_catalog import clear_catalog_cache_for_tests


@pytest.fixture(autouse=True)
def _stub_recipe_translate(monkeypatch: pytest.MonkeyPatch) -> None:
    """Avoid real Gemini calls when saving bilingual library files."""

    async def fake_translate(payload, *, source_locale, target_locale):
        return payload

    monkeypatch.setattr(
        "cooking_agent.recipe_files.translate_recipe_payload",
        fake_translate,
    )


@pytest.fixture
def isolated_recipes_dir(tmp_path, monkeypatch: pytest.MonkeyPatch):
    d = tmp_path / "recipes_lib"
    d.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("COOKING_RECIPES_DIR", str(d))
    clear_catalog_cache_for_tests()
    yield d
    clear_catalog_cache_for_tests()


def test_library_list_empty(isolated_recipes_dir, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("COOKING_LIVE_NATIVE_TOOLS", raising=False)
    from main import app

    c = TestClient(app)
    r = c.get("/api/cooking/library")
    assert r.status_code == 200
    assert r.json()["items"] == []


def test_library_create_read_update_delete(isolated_recipes_dir, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("COOKING_LIVE_NATIVE_TOOLS", raising=False)
    from main import app

    c = TestClient(app)
    body = {
        "recipe": {
            "recipe_title": "测试菜",
            "ingredients": ["蛋"],
            "steps": [{"label": "打散", "duration_min": 1, "notes": None}],
        },
        "filename": "test_dish.json",
    }
    r = c.post("/api/cooking/library", json=body)
    assert r.status_code == 200
    assert r.json()["filename"] == "test_dish.json"

    disk = json.loads((isolated_recipes_dir / "test_dish.json").read_text(encoding="utf-8"))
    assert disk.get("version") == 2
    assert "zh" in disk and "en" in disk

    r2 = c.get("/api/cooking/library")
    assert len(r2.json()["items"]) == 1
    assert r2.json()["items"][0]["recipe_title"] == "测试菜"

    r3 = c.get("/api/cooking/library/item", params={"filename": "test_dish.json"})
    assert r3.status_code == 200
    assert r3.json()["recipe"]["recipe_title"] == "测试菜"

    r4 = c.put(
        "/api/cooking/library/item?filename=test_dish.json&locale=zh",
        json={
            "recipe_title": "测试菜",
            "ingredients": ["蛋", "盐"],
            "steps": [{"label": "打散", "duration_min": 1, "notes": "加盐"}],
        },
    )
    assert r4.status_code == 200

    r5 = c.delete("/api/cooking/library/item", params={"filename": "test_dish.json"})
    assert r5.status_code == 200
    r6 = c.get("/api/cooking/library")
    assert r6.json()["items"] == []


def test_library_create_conflict(isolated_recipes_dir, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("COOKING_LIVE_NATIVE_TOOLS", raising=False)
    from main import app

    c = TestClient(app)
    recipe = {
        "recipe_title": "A",
        "step_labels": ["x"],
    }
    assert c.post("/api/cooking/library", json={"recipe": recipe, "filename": "a.json"}).status_code == 200
    r2 = c.post("/api/cooking/library", json={"recipe": recipe, "filename": "a.json"})
    assert r2.status_code == 409
