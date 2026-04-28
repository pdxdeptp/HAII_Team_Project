# Cooking Voice Assistant — Architecture Source of Truth

This document defines the technical stack, layer boundaries, and evolution plan for this production-grade demo. All subsequent implementation and review should follow this document as the authoritative reference; any changes must be reflected here before modifying code.
For detailed phase-by-phase development steps and module implementation guidance, see docs/DEVELOPMENT_PLAN.md

## 1. Project Goal (Phase 1 MVP)

Establish an end-to-end demonstrable loop of "voice in → low-latency bidirectional audio → multimodal reasoning → voice out," with clear extension points reserved for subsequent RAG, observability, and fast/slow path routing.

## 2. Core Tech Stack and Three-Layer Architecture

| Layer | Responsibility | Technology |
|-------|---------------|------------|
| **Frontend (Client)** | Capture/play audio, edge-side voice activity detection and noise suppression, WebRTC connection and UI | React, HTML5, **WebRTC**; **Silero VAD** via **`@ricky0123/vad-web`** (ONNX + onnxruntime-web) gates uplink audio in the browser, with pre/post-gate waveforms and uplink status indicators |
| **Transport Layer** | Full-duplex, low-latency audio stream relay and signaling | **FastRTC** (aligned with the backend FastRTC stack, responsible for media path and real-time delivery) |
| **Middleware / Business Brain** | Session state, tool call orchestration, routing, and business logic | **Python (asyncio)** + **LangGraph**. Uses an **Agentic Tool-Calling (ReAct)** architecture: **LangGraph's graph topology is fixed**, with nodes strictly abstracted as "cognitive functions" (e.g., intent classifier, tool executor). It is **strictly forbidden** to model concrete cooking steps (e.g., "chop onion") as graph nodes. All business state (current recipe, step progress, etc.) lives in a **State Payload (JSON)**, dynamically read and written by the model via **native Tool Calling**. |
| **AI Engine** | End-to-end speech understanding and generation | **Gemini Multimodal Live API** (direct voice interaction, reducing complexity and latency of custom ASR/TTS pipelines) |

**Dependency direction (top to bottom):**
Client ↔ Transport ↔ Middleware ↔ AI Engine (Middleware holds the Gemini Live session and credentials; keys are never exposed to the browser).

**Separating business data from control flow:** Recipe steps and ingredient lists are **state fields**, not "one node per step" in LangGraph. When referencing **Chef-agent**-style practices, understand it as: **fixed-topology workflow + tools + external knowledge store (e.g., its Neo4j graph)** jointly managing recipe data and dynamic updates — not mapping "chop onion → stir-fry beef" as physical graph nodes.

## 3. Fast/Slow Path Routing (Design Constraint)

To simultaneously satisfy "ultra-low-latency voice dialogue" and "acceptable-latency complex tasks," a dual-track strategy is used:

- **Fast path (Hot path)**
  - Route: Browser WebRTC uplink → FastRTC → lightweight Middleware logic → Gemini Multimodal Live.
  - Goal: Conversational continuity, barge-in friendly; avoid heavy retrieval or long-chain tool orchestration on the hot path.
  - Silero VAD (Wasm) suppresses silent/noisy segments on the client side only, reducing fast-path load.

- **Slow path (Cold path)**
  - Route: Requests classified by the **intent classifier / router node** as "needs retrieval / multi-step planning / external API" enter the **fixed-topology** LangGraph flow (tool calls, retrieval, memory writes, and other cognitive nodes); recipe progress itself is still only updated in **State**.
  - Results are merged back into the session via an agreed channel (e.g., a structured summary handed to the Live session for narration, or async push to the frontend; specific merge strategy to be detailed in Section 5 when implemented).

- **Principles**
  - The fast path does not block on the slow path by default; slow path results must have timeouts and fallbacks (e.g., return a brief verbal acknowledgment such as "checking the recipe").
  - Classification and routing are responsible for directing requests to the appropriate **tools and nodes**; graph topology remains stable for testability and observability (LangSmith, etc.).

- **Current Implementation (Middleware)**
  - **`cooking_agent/slow_track_router.py`**: When **`COOKING_SLOW_PATH_GATE=1`** (default) and **`COOKING_TOOL_ROUTER_LLM=1`**, the Tool Router LLM is only called when **`needs_slow_track`** is true; otherwise the Router is skipped to avoid "both a fast and a slow answer for the same utterance." Detection order: keywords / partial transcription (configurable debounce) → optional small-model JSON (**`COOKING_SLOW_ROUTER_USE_LLM`**).
  - **`GeminiLivePassthroughHandler`**: When the slow path is needed, sends a **`[slow-track]`** line via **`send_realtime_input`** (**`format_slow_track_hold_message`**), directing Live to output only a short filler phrase this turn; LangGraph still runs normally and results are synchronized via **`[recipe-state]`** and other channels.
  - **`POST /api/cooking/simulate`** returns **`needs_slow_track`** and **`slow_path_gate`** for integration testing.
  - **Product note**: The above is **instruction-layer** coordination. If the model has already started speaking from audio before receiving **`[slow-track]`**, a very brief pre-emptive audio fragment may still occur — this is a Live dual-channel timing limitation.

- **Native Live Tools (optional)**
  - When **`COOKING_LIVE_NATIVE_TOOLS=1`**, function declarations consistent with **`cooking_tools`** are registered in the **`tools`** field of **`live.connect`**. When the server sends a **`tool_call`**, the middleware **`apply_cooking_tool`** updates State, then **`send_tool_response`** returns a structured **`session`** snapshot to the model, which generates **one** coherent voice response (whether strictly before the audio is determined by model and API behavior, not fully guaranteed by the client).
  - In this mode, the Live hot path **no longer** calls the standalone **`generate_content`** Tool Router and does **not** send **`[slow-track]`**; LangGraph still runs mishap / tool hints but **skips** recipe-switch utterances and keyword advancement that would duplicate the Live tools, to avoid double-updating State.

## 4. RAG (Retrieval-Augmented Generation) Plan

- **Goal**: Provide citable knowledge on the slow path — recipe steps, ingredient substitutions, safety warnings (allergies, raw/cooked food) — to reduce hallucination.
- **Data format (planned)**: Document chunks + metadata (cuisine type, tags, source); vector store and parsing pipeline deployed on the Middleware side or an intranet-accessible service, **never exposing index credentials to the browser**.
- **Integration point**: Independent nodes (ingest/query/rerank) in a LangGraph subgraph, activated by the Supervisor for "knowledge-intensive" intents.
- **Relationship to Live**: Retrieved results are compressed and citation-verified before entering the model context or being used to generate a narration script, avoiding overly long contexts that slow down the fast path.
- **Implemented (v0 + v1)**: `backend/data/knowledge/kitchen_snippets.json` + `cooking_agent/knowledge_retrieval.py` (**keyword hit scoring**); when **`COOKING_KNOWLEDGE_EMBED=1`**, `cooking_agent/knowledge_embed.py` uses **Gemini `embed_content`** to build in-process chunk vectors and **merge-sorts** them with keyword scores (still no external vector store). When `COOKING_KNOWLEDGE_RAG=1`, `tool_hints` goes through retrieval; `GET /api/cooking/knowledge/search` is available for debugging.

## 5. LangSmith Observability Plan

- **Scope**: All LangGraph cognitive nodes, intent/routing decisions, tool calls, and errors; optionally linked to session IDs and anonymized user identifiers.
- **Goal**: Latency distribution, failure rates, routing hit rate, RAG hit rate and empty-retrieval ratio; supports playback and Prompt/graph version comparison.
- **Implementation**: Centralized tracing and sampling rate configuration in Middleware; keys from environment variables; **strictly forbidden** to send tracing keys to the frontend.
- **Implemented (Phase 2 graph)**: `backend/cooking_agent/tracing.py` calls `init_langsmith_tracing()` after loading `.env`; with `LANGCHAIN_TRACING_V2=true` and `LANGCHAIN_API_KEY` (or `LANGSMITH_API_KEY`) configured, LangGraph's `astream` / `ainvoke` reports cooking graph runs to LangSmith via `RunnableConfig` (tags, metadata, run_name) (default project name `LANGCHAIN_PROJECT=cooking-assistant`). Metadata also includes **`llm_tool_router_*`** (Live and simulate). **`maybe_route_tools_via_llm`** uses LangSmith **`@traceable(name="cooking_llm_tool_router")`** to form a sub-chain span under the parent run (requires tracing enabled).
- **LangGraph Studio (local)**: `backend/langgraph.json` maps graph id `cooking` to `cooking_agent/studio_graph.py:graph` (compiled from the same `build_cooking_graph()` source as production). After running `pip install 'langgraph-cli[inmem]'` in `backend/`, run `langgraph dev` and open the Studio URL printed by the CLI (`baseUrl` points to the local API).

## 6. Recipe Library

The Recipe Library is a complete feature module delivered in Phase 2. It supports loading, editing, and AI-assisted generation of recipes within a session, with persistence to JSON files for reuse across sessions.

- **Backend modules**: `cooking_agent/recipe_schema.py` (data structure definitions), `recipe_store.py` (in-memory and JSON file read/write), `recipe_catalog.py` (catalog index and search), `recipe_ai.py` (`generate_recipe_from_prompt` / `refine_recipe_payload`, calling Gemini `generate_content`), `recipe_bilingual.py` (bilingual file dictionary parsing), `recipe_translate.py` (translation pipeline), `recipe_files.py` (file I/O + bilingual/translation composition).
- **REST API**: `GET/POST /api/cooking/library` (list/create); `GET/PUT/DELETE /api/cooking/library/item` (read/update/delete a single item); `POST /api/cooking/library/ai/generate` (natural language description → Gemini generates a structured recipe); `POST /api/cooking/library/ai/refine` (AI refinement of an existing recipe).
- **Frontend**: `src/kitchen/RecipeLibraryPanel.tsx` (browse and select recipes), `RecipeEditor.tsx` (recipe editor), `RecipeSetup.tsx` (session start recipe selection entry), `recipeTypes.ts` (type definitions).
- **Relationship to the voice stream**: After the user selects a recipe in the UI, the frontend calls `POST /api/cooking/bind` to bind the `webrtc_id` to the recipe; the backend `ensure_session` loads the recipe content into Session State and synchronizes the Gemini Live session by injecting a `[recipe-state]` line via `send_realtime_input`. AI generation and refinement are performed server-side with Gemini; keys are never sent to the frontend.

## 7. Security and Configuration (Cross-layer)

- All API keys, Gemini, and LangSmith credentials exist only in server-side environments or secret management services.
- WebRTC signaling and TURN/STUN configuration is delivered through controlled endpoints following the principle of least privilege.
- Input validation, rate limiting, and error message sanitization are enforced by the Middleware (consistent with security standards in `.cursor/rules`).

## 8. Repository Layout (Phase 1 complete + Phase 2 entry points)

- `frontend/`: Vite + React; `src/voice/` (`gatedMic.ts` Silero gate, `VoiceConsole.tsx`, `UplinkStatusBar.tsx`, `WaveformStrip.tsx`), `src/webrtc/fastrtcClient.ts`; `src/kitchen/` (`RecipeEditor.tsx`, `RecipeLibraryPanel.tsx`, `RecipeSetup.tsx`, `recipeTypes.ts` — recipe library editing and browsing UI); `src/i18n/` (i18n support: `LocaleContext.tsx`, `messages.ts`, `types.ts`).
- `backend/`: FastAPI (`GET/PUT /api/cooking/recipe`, `GET /api/cooking/tools`, `GET /api/cooking/recipe-catalog`, `GET /api/cooking/catalog-recipe` (single item detail), `GET /api/cooking/knowledge/search`, `GET /api/cooking/sessions`, `GET /api/cooking/user/{user_id}/sessions`, `GET /api/cooking/session/{webrtc_id}`, `GET /api/cooking/session/{webrtc_id}/live-feed`, `GET /api/cooking/session/{webrtc_id}/graph-log`, recipe library CRUD `GET/POST /api/cooking/library`, `GET/PUT/DELETE /api/cooking/library/item`, `POST /api/cooking/library/ai/generate`, `POST /api/cooking/library/ai/refine`, `POST /api/cooking/bind`, simulate); **`python -m cooking_agent.eval_judge_runner`** (gold-standard regression + optional `--llm-judge`); `gemini_live_handler.py` (`webrtc_id` → `session_store` exclusive state; Live transcription → optional **`tool_call_router`** (`COOKING_TOOL_ROUTER_LLM`) and optional **`COOKING_TOOL_ROUTER_FILLER_TEXT`** → LangGraph → `[recipe-state]` / `[correction]`; forced sync + local `system_prompt` refresh on recipe switch); `cooking_agent/` (`intent_classifier`, `tool_call_router`, `knowledge_retrieval`, `recipe_catalog`, `cooking_tools` / `state_tools`, `session_store`, user progress `persistence` v2, `graph` fixed topology with `resolve_recipe_intent`, `studio_graph.py`, `recipe_store`; recipe library: `recipe_ai`, `recipe_bilingual`, `recipe_translate`, `recipe_files`, `recipe_schema`; utilities: `graph_trace`, `transcription_accumulator`, `live_file_logger`, `live_native_tools`, `prompts`); `data/knowledge/`; `langgraph.json` + `pyproject.toml` (Studio / editable install); `recipes/*.json`.
- `backend/tests/`: pytest suite (`test_audio_utils.py`, `test_audio_pipeline.py`, `test_cooking_graph.py`, `test_recipe_library_api.py`, and 20+ other test files).
- `docs/`: This file and `DEVELOPMENT_PLAN.md`.
- `playground/`: Standalone experiment scripts; does not affect the main application.

**External references (not cloned into the repository):** To prevent third-party source code from polluting the workspace and Cmd+Enter codebase search context, **do not** physically store large reference projects in this repository. When referencing implementations, use **@Web** in Composer or paste specific file/commit-level **GitHub links** as needed. The following are bookmarks only, not dependencies:  
[Remy (UI)](https://github.com/SimonIyamu/Remy-Your-cooking-voice-assistant) · [fastRTC-voice-agent (audio stream)](https://github.com/enricollen/fastRTC-voice-agent) · [Chef-agent (graph logic)](https://github.com/OmNagvekar/Chef-agent)

---

**Document version**: 1.2 (added Recipe Library module and APIs; updated repository layout to full Phase 2 state)  
**Last updated**: See repository git history or manual revision.
