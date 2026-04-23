"""
FastAPI entry: FastRTC /voice + Gemini Live; Phase 2 cooking graph probe APIs.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Annotated, Literal

from dotenv import load_dotenv
from fastapi import Body as FastapiBody
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastrtc.stream import Body, Stream
from pydantic import BaseModel, Field

from langchain_core.runnables import RunnableConfig

from cooking_agent.cooking_tools import tool_definitions_for_api
from cooking_agent.graph import default_demo_state, get_compiled_cooking_graph
from cooking_agent.slow_track_router import (
    classify_needs_slow_track_async,
    slow_path_gate_enabled,
)
from cooking_agent.tool_call_router import maybe_route_tools_via_llm, tool_router_enabled
from cooking_agent.graph_trace import GRAPH_NODE_ORDER, NODE_INFO
from cooking_agent.knowledge_embed import knowledge_embed_enabled
from cooking_agent.knowledge_retrieval import search_kitchen_knowledge
from cooking_agent.recipe_ai import generate_recipe_from_prompt, refine_recipe_payload
from cooking_agent.recipe_catalog import (
    catalog_recipe_as_payload_dict,
    list_recipe_catalog_ui_items,
    list_recipe_titles,
)
from cooking_agent.recipe_files import (
    delete_library_file,
    list_library_items,
    merge_write_library_recipe,
    read_library_file,
    suggest_new_filename,
)
from cooking_agent.recipe_schema import RecipePayload
from cooking_agent import live_file_logger, recipe_store, session_store
from cooking_agent.tracing import init_langsmith_tracing
from gemini_live_handler import GeminiLivePassthroughHandler

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class CookingWebRtcStream(Stream):
    """Bind offer `webrtc_id` onto the handler so it matches the client + /api/cooking/bind."""

    async def offer(self, body: Body):
        res = await super().offer(body)
        h = self.handlers.get(body.webrtc_id)
        if isinstance(h, GeminiLivePassthroughHandler):
            h.bind_client_webrtc_id(str(body.webrtc_id))
        return res

_env_path = Path(__file__).resolve().parent / ".env"
load_dotenv(_env_path)
init_langsmith_tracing()

logging.info(
    "Live session JSONL destination (COOKING_LIVE_LOG_DIR): %s",
    live_file_logger.log_destination_hint(),
)

_recipe_env = os.environ.get("COOKING_RECIPE_PATH", "").strip()
if _recipe_env:
    try:
        recipe_store.load_json_file(Path(_recipe_env))
        logging.info("Loaded recipe from COOKING_RECIPE_PATH=%s", _recipe_env)
    except Exception:
        logging.exception("COOKING_RECIPE_PATH load failed, keeping built-in demo recipe")

stream = CookingWebRtcStream(
    GeminiLivePassthroughHandler(),
    modality="audio",
    mode="send-receive",
    rtc_configuration=None,
)

app = FastAPI(title="Cooking Assistant — Audio + Cooking Graph (Phase 2 scaffold)")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:5173",
        "http://localhost:5173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
stream.mount(app, path="/voice")


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


class LibraryCreateBody(BaseModel):
    recipe: RecipePayload
    filename: str | None = Field(default=None, max_length=200)
    apply_session_template: bool = False
    locale: Literal["zh", "en"] = "zh"


class LibraryAiGenerateBody(BaseModel):
    prompt: str = Field(..., min_length=1, max_length=4000)
    locale: Literal["zh", "en"] = "zh"


class LibraryAiRefineBody(BaseModel):
    recipe: RecipePayload
    instruction: str = Field(..., min_length=1, max_length=2000)
    locale: Literal["zh", "en"] = "zh"


class CookingBindBody(BaseModel):
    """Call before WebRTC offer so the same webrtc_id restores user progress."""

    webrtc_id: str = Field(..., min_length=1, max_length=256)
    user_id: str = Field(..., min_length=1, max_length=256)
    ui_locale: Literal["zh", "en"] = "zh"


@app.post("/api/cooking/bind")
async def cooking_bind(body: CookingBindBody) -> dict:
    wid = body.webrtc_id.strip()
    session_store.bind_webrtc_to_user(wid, body.user_id.strip())
    session_store.set_ui_locale(wid, body.ui_locale)
    session_store.ensure_session(wid)
    return {"ok": True}


@app.get("/api/cooking/user/{user_id}/sessions")
async def cooking_user_active_sessions(user_id: str) -> dict:
    """
    In-memory ``webrtc_id`` values still active and bound to this ``user_id``
    (same process as the API server).
    """
    uid = user_id.strip()
    if not uid:
        raise HTTPException(status_code=400, detail="empty user_id")
    return {
        "user_id": uid,
        "webrtc_ids": session_store.list_active_webrtc_for_user(uid),
    }


class CookingSimulateBody(BaseModel):
    """Simulate one user utterance against the cooking graph (no WebRTC unless webrtc_id)."""

    user_text: str = ""
    current_step_index: int | None = Field(
        default=None,
        ge=0,
        description="Override starting step index for the demo recipe",
    )
    webrtc_id: str | None = Field(
        default=None,
        description="If set, load state from an active voice session (404 if unknown)",
    )
    llm_tool_router: bool | None = Field(
        default=None,
        description="Override COOKING_TOOL_ROUTER_LLM: run Gemini tool router before the graph",
    )


@app.get("/api/cooking/sessions")
async def cooking_list_sessions() -> dict:
    return {"webrtc_ids": session_store.list_session_ids()}


@app.get("/api/cooking/session/{webrtc_id}")
async def cooking_get_session(webrtc_id: str) -> dict:
    snap = session_store.get_snapshot(webrtc_id)
    if snap is None:
        raise HTTPException(status_code=404, detail="unknown webrtc_id")
    return {"webrtc_id": webrtc_id, "state": snap}


@app.get("/api/cooking/session/{webrtc_id}/live-feed")
async def cooking_live_feed(
    webrtc_id: str,
    after_graph_seq: int = 0,
    after_input_tx_seq: int = 0,
    after_model_tx_seq: int = 0,
    after_injected_seq: int = 0,
) -> dict:
    """
    Poll Gemini Live input/output transcriptions (server-side), injected client text,
    and LangGraph runs.
    """
    wid = webrtc_id.strip()
    payload = session_store.fetch_live_feed(
        wid,
        max(0, after_graph_seq),
        max(0, after_input_tx_seq),
        max(0, after_model_tx_seq),
        max(0, after_injected_seq),
    )
    if payload is None:
        raise HTTPException(status_code=404, detail="unknown webrtc_id or session ended")
    return {
        **payload,
        "node_order": list(GRAPH_NODE_ORDER),
        "node_info": NODE_INFO,
    }


@app.get("/api/cooking/session/{webrtc_id}/graph-log")
async def cooking_graph_log(webrtc_id: str, after_seq: int = 0) -> dict:
    """
    Poll LangGraph execution records for an active voice session (same webrtc_id as WebRTC).

    `after_seq`: only return runs with seq greater than this (default 0 = all in buffer).
    """
    wid = webrtc_id.strip()
    payload = session_store.fetch_graph_runs(wid, max(0, after_seq))
    if payload is None:
        raise HTTPException(status_code=404, detail="unknown webrtc_id or session ended")
    return {
        **payload,
        "node_order": list(GRAPH_NODE_ORDER),
        "node_info": NODE_INFO,
    }


@app.get("/api/cooking/tools")
async def cooking_list_agent_tools() -> dict:
    """Tool names + JSON schemas for LLM Tool Calling integration (debug / clients)."""
    return {"tools": tool_definitions_for_api()}


@app.get("/api/cooking/recipe-catalog")
async def cooking_recipe_catalog_titles(
    locale: str = Query("zh", pattern="^(zh|en)$"),
) -> dict:
    """
    Localized picker rows plus ``titles`` (same order) for compatibility.
    Voice/catalog matching still uses all languages via ``list_recipe_titles`` on the server.
    """
    items = list_recipe_catalog_ui_items(locale)
    return {
        "locale": locale,
        "items": items,
        "titles": [x["recipe_title"] for x in items],
    }


@app.get("/api/cooking/catalog-recipe")
async def cooking_catalog_recipe_detail(
    title: str | None = Query(None, min_length=1, max_length=200),
    filename: str | None = Query(None, min_length=1, max_length=200),
    locale: str = Query("zh", pattern="^(zh|en)$"),
) -> dict:
    """Full recipe for catalog title or for a library ``filename`` + locale."""
    if filename and filename.strip():
        data = read_library_file(filename.strip(), locale)
        return {"recipe": data}
    if not title or not str(title).strip():
        raise HTTPException(status_code=400, detail="provide title or filename")
    payload = catalog_recipe_as_payload_dict(str(title).strip())
    if not payload:
        raise HTTPException(status_code=404, detail="unknown catalog title")
    return {"recipe": payload}


@app.get("/api/cooking/knowledge/search")
async def cooking_knowledge_search(q: str = "", top_k: int = 2) -> dict:
    """Debug: keyword-scored snippets from ``kitchen_snippets.json`` (RAG v0)."""
    k = min(max(int(top_k), 1), 16)
    hits = search_kitchen_knowledge(q.strip(), top_k=k)
    return {
        "query": q.strip(),
        "hits": hits,
        "knowledge_embed_enabled": knowledge_embed_enabled(),
    }


@app.get("/api/cooking/recipe")
async def cooking_get_recipe() -> dict:
    return {"recipe": recipe_store.get_recipe_template()}


@app.put("/api/cooking/recipe")
async def cooking_put_recipe(payload: RecipePayload) -> dict:
    recipe_store.set_recipe(payload)
    return {"ok": True, "recipe": recipe_store.get_recipe_template()}


@app.get("/api/cooking/library")
async def cooking_library_list(
    locale: str = Query("zh", pattern="^(zh|en)$"),
) -> dict:
    """JSON recipe files in ``COOKING_RECIPES_DIR`` (user library)."""
    return {"locale": locale, "items": list_library_items(locale)}


@app.get("/api/cooking/library/item")
async def cooking_library_get_item(
    filename: str = Query(..., min_length=1, max_length=200),
    locale: str = Query("zh", pattern="^(zh|en)$"),
) -> dict:
    data = read_library_file(filename, locale)
    return {"filename": filename.strip(), "locale": locale, "recipe": data}


@app.post("/api/cooking/library")
async def cooking_library_create(body: LibraryCreateBody) -> dict:
    fn = (body.filename or "").strip() or suggest_new_filename(body.recipe.recipe_title)
    await merge_write_library_recipe(fn, body.recipe, body.locale, overwrite=False)
    if body.apply_session_template:
        recipe_store.set_recipe(body.recipe)
    return {"ok": True, "filename": fn}


@app.put("/api/cooking/library/item")
async def cooking_library_update_item(
    recipe: Annotated[RecipePayload, FastapiBody()],
    filename: str = Query(..., min_length=1, max_length=200),
    locale: str = Query("zh", pattern="^(zh|en)$"),
) -> dict:
    await merge_write_library_recipe(filename, recipe, locale, overwrite=True)
    return {"ok": True, "filename": filename.strip(), "locale": locale}


@app.delete("/api/cooking/library/item")
async def cooking_library_delete_item(
    filename: str = Query(..., min_length=1, max_length=200),
) -> dict:
    delete_library_file(filename)
    return {"ok": True}


@app.post("/api/cooking/library/ai/generate")
async def cooking_library_ai_generate(body: LibraryAiGenerateBody) -> dict:
    try:
        r = await generate_recipe_from_prompt(
            body.prompt,
            output_locale=body.locale,
        )
    except Exception as e:
        logger.exception("library AI generate")
        raise HTTPException(status_code=502, detail=str(e)) from e
    return {"recipe": r.model_dump(mode="json"), "locale": body.locale}


@app.post("/api/cooking/library/ai/refine")
async def cooking_library_ai_refine(body: LibraryAiRefineBody) -> dict:
    try:
        cur = body.recipe.model_dump(mode="json")
        r = await refine_recipe_payload(
            cur,
            body.instruction,
            output_locale=body.locale,
        )
    except Exception as e:
        logger.exception("library AI refine")
        raise HTTPException(status_code=502, detail=str(e)) from e
    return {"recipe": r.model_dump(mode="json"), "locale": body.locale}


def _simulate_initial_state(body: CookingSimulateBody) -> dict:
    if body.webrtc_id:
        snap = session_store.get_snapshot(body.webrtc_id)
        if snap is None:
            raise HTTPException(status_code=404, detail="unknown webrtc_id")
        state = dict(snap)
    else:
        state = dict(default_demo_state())
    state["last_user_text"] = body.user_text
    if body.current_step_index is not None:
        state["current_step_index"] = body.current_step_index
    return state


@app.post("/api/cooking/simulate")
async def cooking_simulate(body: CookingSimulateBody) -> dict:
    state = _simulate_initial_state(body)
    llm_delta: dict[str, object] = {}
    router_on = tool_router_enabled(body.llm_tool_router)
    needs_slow = False
    if router_on:
        if slow_path_gate_enabled():
            needs_slow = await classify_needs_slow_track_async(body.user_text, state)
        else:
            needs_slow = True

    router_checked = bool(router_on and (not slow_path_gate_enabled() or needs_slow))
    if router_on and needs_slow:
        llm_delta = await maybe_route_tools_via_llm(
            body.user_text,
            state,
            override_enable=body.llm_tool_router,
        )
        if llm_delta:
            state.update(llm_delta)
    cfg: RunnableConfig = {
        "tags": ["cooking-graph", "simulate-api"],
        "run_name": "cooking-graph-simulate",
        "metadata": {
            "webrtc_id": (body.webrtc_id or "")[:128],
            "source": "simulate_api",
            "llm_tool_router_checked": router_checked,
            "llm_tool_router_hit": bool(llm_delta),
            "llm_tool_router_keys": sorted(llm_delta.keys()) if llm_delta else [],
            "slow_path_gate": slow_path_gate_enabled(),
            "needs_slow_track": needs_slow,
        },
    }
    out = await get_compiled_cooking_graph().ainvoke(state, config=cfg)
    return {
        "state": out,
        "llm_tool_delta": llm_delta,
        "needs_slow_track": needs_slow,
        "slow_path_gate": slow_path_gate_enabled(),
    }
