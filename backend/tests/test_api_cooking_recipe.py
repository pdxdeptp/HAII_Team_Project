from __future__ import annotations

from fastapi.testclient import TestClient

from main import app


def test_get_put_recipe() -> None:
    c = TestClient(app)
    r = c.get("/api/cooking/recipe")
    assert r.status_code == 200
    assert "recipe_title" in r.json()["recipe"]

    r2 = c.put(
        "/api/cooking/recipe",
        json={"recipe_title": "API 测试", "step_labels": ["一步", "两步"]},
    )
    assert r2.status_code == 200
    assert r2.json()["recipe"]["recipe_title"] == "API 测试"

    r3 = c.get("/api/cooking/recipe")
    assert r3.json()["recipe"]["recipe_title"] == "API 测试"


def test_catalog_recipe_detail() -> None:
    c = TestClient(app)
    r = c.get("/api/cooking/catalog-recipe", params={"title": "海鲜饭"})
    assert r.status_code == 200
    rec = r.json()["recipe"]
    assert rec["recipe_title"] == "海鲜饭"
    assert rec["steps"]
    assert isinstance(rec["ingredients"], list)


def test_catalog_recipe_unknown() -> None:
    c = TestClient(app)
    r = c.get("/api/cooking/catalog-recipe", params={"title": "不存在的菜名XYZ"})
    assert r.status_code == 404


def test_simulate_returns_mishap_hint() -> None:
    c = TestClient(app)
    r = c.post(
        "/api/cooking/simulate",
        json={"user_text": "盐放多了怎么办"},
    )
    assert r.status_code == 200
    data = r.json()
    assert data.get("llm_tool_delta") == {}
    assert data.get("needs_slow_track") is False
    assert data.get("slow_path_gate") is True
    hint = (data["state"].get("pending_model_hint") or "").strip()
    assert hint
    assert "补救" in hint


def test_simulate_unknown_webrtc_returns_404() -> None:
    c = TestClient(app)
    r = c.post(
        "/api/cooking/simulate",
        json={"user_text": "hi", "webrtc_id": "nonexistent-id"},
    )
    assert r.status_code == 404


def test_list_sessions_ok() -> None:
    c = TestClient(app)
    r = c.get("/api/cooking/sessions")
    assert r.status_code == 200
    assert "webrtc_ids" in r.json()


def test_bind_endpoint() -> None:
    c = TestClient(app)
    r = c.post(
        "/api/cooking/bind",
        json={"webrtc_id": "bind-test-wid", "user_id": "bind-test-user"},
    )
    assert r.status_code == 200
    assert r.json().get("ok") is True
