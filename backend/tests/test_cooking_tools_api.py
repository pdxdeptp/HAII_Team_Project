"""Agent tool schemas + apply_cooking_tool."""

from __future__ import annotations

from fastapi.testclient import TestClient

from cooking_agent.cooking_tools import apply_cooking_tool
from cooking_agent.graph import default_demo_state
from main import app


def test_get_tools_endpoint() -> None:
    c = TestClient(app)
    r = c.get("/api/cooking/tools")
    assert r.status_code == 200
    tools = r.json().get("tools") or []
    names = {t["name"] for t in tools}
    assert "switch_recipe_from_utterance" in names
    assert "set_improvised_recipe" in names
    assert "advance_cooking_step" in names


def test_get_recipe_catalog() -> None:
    c = TestClient(app)
    r = c.get("/api/cooking/recipe-catalog")
    assert r.status_code == 200
    titles = r.json().get("titles") or []
    assert "海鲜饭" in titles
    assert "番茄炒蛋" in titles


def test_knowledge_search_endpoint() -> None:
    c = TestClient(app)
    r = c.get("/api/cooking/knowledge/search", params={"q": "没有番茄", "top_k": 1})
    assert r.status_code == 200
    data = r.json()
    assert "knowledge_embed_enabled" in data
    hits = data.get("hits") or []
    assert hits
    assert hits[0].get("score", 0) >= 1


def test_apply_switch_by_title() -> None:
    s = dict(default_demo_state())
    delta, msg = apply_cooking_tool(
        "switch_recipe_by_title",
        {"recipe_title": "海鲜饭"},
        s,
    )
    assert delta.get("recipe_title") == "海鲜饭"
    assert "switched" in msg


def test_apply_advance_step() -> None:
    s = dict(default_demo_state())
    delta, _ = apply_cooking_tool("advance_cooking_step", {}, s)
    assert int(delta.get("current_step_index") or 0) == 1


def test_apply_set_improvised_recipe() -> None:
    s = dict(default_demo_state())
    delta, msg = apply_cooking_tool(
        "set_improvised_recipe",
        {
            "recipe_title": "胡萝卜烧排骨（即兴）",
            "ingredients": ["排骨", "胡萝卜", "酱油"],
            "step_labels": ["排骨焯水沥干", "炒糖色下排骨", "加酱油水焖40分钟", "下胡萝卜收汁"],
        },
        s,
    )
    assert delta.get("recipe_title") == "胡萝卜烧排骨（即兴）"
    assert len(delta.get("step_labels") or []) == 4
    assert int(delta.get("current_step_index") or 0) == 0
    assert "improvised" in msg


def test_apply_set_improvised_recipe_idempotent() -> None:
    s = dict(default_demo_state())
    args = {
        "recipe_title": "Test dish",
        "step_labels": ["a", "b"],
    }
    d1, _ = apply_cooking_tool("set_improvised_recipe", args, s)
    assert d1.get("recipe_title") == "Test dish"
    work = {**s, **d1}
    d2, _ = apply_cooking_tool("set_improvised_recipe", args, work)
    assert d2 == {}
