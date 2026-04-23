from __future__ import annotations

from pathlib import Path

import pytest

from pydantic import ValidationError

from cooking_agent.recipe_schema import RecipePayload
from cooking_agent import recipe_store


def test_put_and_get_roundtrip(tmp_path: Path) -> None:
    recipe_store.set_recipe(
        RecipePayload(
            recipe_title="测试菜",
            step_labels=["a", "b"],
        )
    )
    assert recipe_store.get_recipe_template()["recipe_title"] == "测试菜"
    st = recipe_store.new_session_state()
    assert st["step_labels"] == ["a", "b"]
    assert st["steps_detail"] == [
        {"label": "a", "duration_min": None, "notes": None},
        {"label": "b", "duration_min": None, "notes": None},
    ]
    assert st["current_step_index"] == 0


def test_load_json_file(tmp_path: Path) -> None:
    p = tmp_path / "r.json"
    p.write_text(
        '{"recipe_title":"凉拌黄瓜","step_labels":["拍碎","加蒜","淋油"]}',
        encoding="utf-8",
    )
    recipe_store.load_json_file(p)
    assert recipe_store.get_recipe_template()["recipe_title"] == "凉拌黄瓜"


def test_rejects_blank_step_labels() -> None:
    with pytest.raises(ValidationError):
        RecipePayload(recipe_title="x", step_labels=["  \t  "])


def test_steps_form_roundtrip() -> None:
    recipe_store.set_recipe(
        RecipePayload(
            recipe_title="结构化",
            steps=[
                {"label": "一步", "duration_min": 2, "notes": "注意火候"},
            ],
            ingredients=["  面粉  ", ""],
        )
    )
    t = recipe_store.get_recipe_template()
    assert t["step_labels"] == ["一步"]
    assert t["steps_detail"][0]["duration_min"] == 2
    assert t["ingredients"] == ["面粉"]
