# Cooking Voice Assistant — Technical Development Plan

## I. System Architecture Design

This system uses a three-layer architecture of **frontend audio streaming + Python middleware + multimodal LLM API**, ensuring ultra-low interaction latency and strong context management capabilities.

| Module | Core Tech Stack | Core Responsibility | Reference Open-Source Project |
|--------|----------------|--------------------|-----------------------------|
| Frontend (Client) | React / HTML5, WebRTC | Microphone state visualization, VAD (silence detection), establishing real-time audio channel | Remy UI |
| Transport Layer | FastRTC | Provides low-latency, full-duplex audio streaming between browser and Python server | fastRTC-voice-agent |
| Business Brain (Middleware) | LangGraph, Python (Asyncio) | Fixed-topology cognitive nodes + recipe progress in State + Tool Calling; deviation scenarios update state via tools rather than changing graph structure | Chef-agent (workflow + tools + graph, not "one node per step") |
| AI Engine | Gemini Multimodal Live API | Core multimodal speech understanding and generation, enabling end-to-end direct interaction | (Official API) |

## II. Development Phase Plan

### Phase 1: Infrastructure — Establishing the End-to-End Audio Stream

**Goal:** Achieve the minimum viable loop of "user speaks → frontend captures → backend passes through → LLM responds with voice."

- **Frontend extraction and adaptation**: Extract UI components from Remy-Your-cooking-voice-assistant (e.g., microphone glow, listening state transitions).
- **FastRTC integration**: Following fastRTC-voice-agent, establish a WebRTC channel between the frontend and the Python backend.
- **Connect to the real-time LLM API**: Use WebSocket in the Python backend to connect to a multimodal API with native audio stream support.
- **Data pipeline**: Seamlessly forward audio frames received by FastRTC from the frontend to the API; directly pipe the audio stream returned by the API back to FastRTC for playback.
- **Pitfall note**: At this stage, add no recipe logic whatsoever — purely test the low-latency "I say a sentence, AI responds in a second" experience.

---

**Phase 1 Completion Status (current repository)**

| Layer | Implemented |
|-------|-------------|
| Backend | FastAPI; FastRTC `Stream` mounted at `/voice`; `GeminiLivePassthroughHandler` with bidirectional audio to Gemini Multimodal Live; `audio_stream_end`, uplink RMS, and configurable `GEMINI_LIVE_*` environment variables; `GET /health`; CORS dev origins |
| Frontend | Vite + React; FastRTC signaling client; **Silero VAD** (`@ricky0123/vad-web`) gating uplink; three waveforms (pre-gate / post-gate / remote); **uplink status bar** (green/grey dot + post-gate RMS); VAD can be disabled for passthrough comparison; `VITE_API_BASE` |
| Tests | `pytest`: `audio_utils`, WebRTC pipeline, etc. (`backend/tests/`) |
| Local run | Backend: `cd backend && .venv/bin/uvicorn main:app --host 127.0.0.1 --port 8000` (do not rely on global `uvicorn`); Frontend: `cd frontend && npm run dev` |

---

### Phase 2: Business Logic Injection — Assembling the LangGraph Brain

**Goal:** Enable the system not only to converse but also to remember recipes and handle unexpected situations; **architecturally** fully decoupled from "one LangGraph node per step."

**Build a data-driven global state (State-Driven Context):** Abandon the approach of parsing recipes into **physical graph nodes** (e.g., a directed graph where "chop onion → stir-fry beef" each occupies a node). Define a global **`AgentState` / cooking state** object that holds only abstract data (e.g., `{"current_recipe": "Tomato Egg Stir-fry", "step_index": 2, …}`); step lists, ingredients, etc. are all fields within State, overwritten as tools execute and the model makes decisions.

**Introduce native Tool Calling:** Abstract executable kitchen-side capabilities as independent Python tools (e.g., `switch_recipe(new_recipe_name)`, `recalculate_substitute(ingredient)`, `advance_step()`, `record_mishap(...)`). The LLM **autonomously selects and calls** tools when needed; tool return values are written back to State.

**Dynamic routing and state overwrite (target flow):**
1. User input (transcribed text) enters the **Intent Classifier (classification node)**, which distinguishes "follow current step / advance / deviation or anomaly," etc.
2. If a **deviation** occurs (e.g., "I want to switch to seafood rice"), route to the **Tool Caller** path, where the model decides to call tools such as `switch_recipe("seafood rice")`.
3. Tool execution results **directly overwrite** the global State (e.g., `current_recipe` updated, `step_index` reset to zero, new step list loaded if needed).
4. Via **`send_realtime_input` injected sync lines**, session-level context refresh, or (if supported by the API) **Context / System instruction reset**, keep the Gemini Live side aligned with the latest State to prevent the old system prompt from locking the model onto the previous recipe.

**Design for Failures:** Mishap-type intents still update State fields such as `pending_hint` via classification + tools (or dedicated remediation tools), and are injected into Live via the `[correction]` channel. **Do not add permanent topology branches in LangGraph for each error class** — this would cause graph explosion.

**Gap with current repository implementation (honest annotation):** `cooking_agent/graph.py` already uses a **fixed topology** (`resolve_recipe_intent` → keyword advancement → mishap → tool hint stub), with recipes and progress only in **State**. Recipe switching uses catalog matching + `send_realtime_input` injecting `[recipe-state]` (plus `system_prompt` string refresh inside the handler) to align Live and avoid locking onto the previous recipe. **`cooking_agent/cooking_tools.py`** provides **tool names + JSON Schema + `apply_cooking_tool`**; **`tool_call_router.py`** with **`COOKING_TOOL_ROUTER_LLM=1`** applies **`generate_content` function calling** to transcriptions before the graph, merges into State, and is chained before and after the deterministic graph. The hot path defaults to primarily **deterministic** `state_tools`. **Fast/slow path coordination (implemented):** With **`COOKING_SLOW_PATH_GATE=1` (default)**, the Tool Router only runs after **`slow_track_router`** (keywords + optional **`COOKING_SLOW_ROUTER_USE_LLM`**) determines "slow path needed"; a **`[slow-track]`** injection line then directs Live to say a short filler phrase this turn (e.g., **`COOKING_SLOW_HOLD_EXAMPLE_PHRASE`**), followed by synchronization via **`[recipe-state]`** etc. **Limitation:** There is no protocol-level way to prevent Live from starting voice before receiving the text; a true "no full answer until slow path completes" requirement would need product-layer interruption or uplink gating. **Not yet implemented:** External vector store (Milvus/Qdrant); multi-user indexing policy at step 8 API level (single-process in-memory index).

---

**Phase 2 Current Iteration (completed steps)**

1. **Step 1 complete**: `backend/cooking_agent/` — in-memory recipe state + LangGraph minimal graph (step advancement placeholder logic); `POST /api/cooking/simulate` for integration testing and automation probes (bypasses WebRTC).
2. **Step 2 complete**: Gemini Live enables `input_audio_transcription`; `ainvoke` graph after transcription is finalized; if `current_step_index` changes, `send_realtime_input(text=…)` injects the `[recipe-state]` sync line (avoiding tight coupling to the missing `system_instruction` hot-update API). Environment variable `COOKING_LIVE_AGENT=0` disables the entire pipeline.
3. **Step 3 complete (this round)**: Thread-safe recipe template storage; `GET/PUT /api/cooking/recipe`; optional `COOKING_RECIPE_PATH` pointing to a JSON file; LangGraph adds `classify_mishap` node (keyword routing placeholder), injecting `pending_model_hint` + `[correction]` text into Live; `recipes/*.json` examples.
4. **Step 4 complete**: `cooking_agent/intent_classifier.py` — **`COOKING_INTENT_MODEL` in `.env`** can manually specify a small model (defaults to `gemini-3-flash-preview` when unset) for mishap JSON classification and `remediation_zh`; falls back to keywords on failure or missing key; `COOKING_INTENT_USE_LLM=0` for fully offline operation. `session_store` isolates session state by **`webrtc_id`** (`ensure_session` / `release_session`), aligned with FastRTC `current_context`; `GET /api/cooking/sessions`, `GET /api/cooking/session/{id}` for debugging; `simulate` can accept a `webrtc_id` to do a read-only fork simulation on an existing session (no write-back to Live).
5. **Step 5 complete**: User progress **v2 snapshot** (`persist_version:2`, including `step_labels` / `steps_detail` / `ingredients`): `save_progress` can still restore after a recipe switch; `POST /api/cooking/bind` + `ensure_session` merges disk state. `GET /api/cooking/tools` (tool definitions), `GET /api/cooking/recipe-catalog` (catalog recipe name list); `tool_advance_step_explicit`, `tool_switch_recipe_by_title` available in `state_tools` / `apply_cooking_tool`.
6. **Step 6 complete (optional slow path)**: With environment variable **`COOKING_TOOL_ROUTER_LLM=1`**, on Live and **`POST /api/cooking/simulate`** (`llm_tool_router` override available), applies **`generate_content` + function calling** to transcriptions before LangGraph, writes back to State via **`apply_cooking_tool`** (defaults to `switch_recipe_*` only; `COOKING_TOOL_ROUTER_ALLOW_ADVANCE=1` also enables `advance_cooking_step` to avoid duplicate advancement with keyword triggers). Model id: **`COOKING_TOOL_ROUTER_MODEL`**, falls back to **`COOKING_INTENT_MODEL`** then code default if unset.
7. **Step 7 complete (RAG v0 + eval scaffold + slow path filler)**: With **`COOKING_KNOWLEDGE_RAG=1`**, substitution-type questions first go through **`data/knowledge/kitchen_snippets.json`** keyword search (`knowledge_retrieval.py`), then fall back to the dictionary; **`GET /api/cooking/knowledge/search`** for debugging; **`tests/fixtures/cooking_eval_gold.json`** + **`test_cooking_eval_gold.py`** offline gold-standard regression; **`COOKING_TOOL_ROUTER_FILLER_TEXT`** injects **`[step-hint]`** before the LLM call when Tool Router is enabled; **`COOKING_PROMPT_BREVITY`** tightens Live system instruction word-count preference.
8. **Step 8 complete (observability + multi-connection index)**: Graph run log **`package_run_for_client`** includes **`llm_tool_delta`** / **`tool_router_checked`** and summary lines; JSONL **`graph_run`** adds **`llm_tool_router_keys`**; LangGraph **`RunnableConfig.metadata`** includes **`llm_tool_router_*`** (Live and simulate); **`GET /api/cooking/user/{user_id}/sessions`** lists `webrtc_id`s currently active and bound within the process; frontend Live debug panel shows router increments.
9. **Step 9 complete (embedding RAG v1 + judge script + LangSmith sub-chain)**: With **`COOKING_KNOWLEDGE_EMBED=1`**, uses **Gemini `embed_content`** to build **in-process** document vectors and **weighted merge** with keyword hits (no Milvus); **`GET /api/cooking/knowledge/search`** returns **`knowledge_embed_enabled`**; **`cooking_agent/eval_judge.py`** + **`python -m cooking_agent.eval_judge_runner`** (optional **`--llm-judge`**, fixture field **`judge_criteria_zh`**); **`@traceable` "cooking_llm_tool_router"** wraps **`maybe_route_tools_via_llm`** (LangSmith sub-run).
10. **Next steps**: Vector store persistence / multi-replica sharing, RAG as independent LangSmith node, Phase 3 kitchen noise parameter tuning.

---

### Phase 3: Deep Kitchen Scenario Optimization (Tuning & Edge Cases)

**Goal:** Address the problems of high kitchen noise and overly verbose AI responses.

- **Frontend VAD threshold tuning**: Phase 1 already integrates Silero gating with an optional VAD bypass. This phase targets chopping/range-hood-fan scenarios by tuning model and gating parameters (in coordination with backend `GEMINI_LIVE_ACTIVITY_RMS` etc.) to reduce false triggers and invalid uplink.
- **System Prompt hard constraints**: Forcefully inject brevity instructions in all context passed to the LLM (e.g., "You are a kitchen assistant. Replies must be under 15 words. Never explain reasoning. Issue instructions directly."), enforcing strict output length limits.

## III. Core Reference Repositories

You can directly fork or clone the following projects to extract the required modules:

**Frontend Interaction & UI Reference**
- Project: SimonIyamu/Remy-Your-cooking-voice-assistant
- Link: https://github.com/SimonIyamu/Remy-Your-cooking-voice-assistant
- Key extractions: React frontend components, microphone state management hooks.

**Recipe State Management & Graph Logic Reference**
- Project: OmNagvekar/Chef-agent
- Link: https://github.com/OmNagvekar/Chef-agent
- Key extractions: The collaboration pattern of **LangGraph fixed workflow + Tool Calling + external knowledge store (e.g., its Neo4j)**; recipe progress and content are **state and graph data**, not "one LangGraph node per cooking step." When adapting, an in-memory dictionary or SQLite can replace Neo4j to reduce latency, but do not mistakenly model business steps as graph topology.

**Low-Latency Audio Streaming Reference**
- Project: enricollen/fastRTC-voice-agent
- Link: https://github.com/enricollen/fastRTC-voice-agent
- Key extractions: Core boilerplate for establishing a WebRTC channel between frontend and backend.

---

## Phase 2: Cooking Agent Architecture Evolution

### Core Goals and Architectural Principles

Phase 1 (open-source project integration) resolved the foundational audio/video channel and data flow issues, producing an MVP (Minimum Viable Product). Phase 2's core goals are **system robustness and agent depth** — by introducing edge computing, async stream control, multi-agent routing, and an observability system, evolving the system from a scripted assistant with "business steps incorrectly coupled to LangGraph topology" to an industrial-grade agent built on "fixed cognitive topology + State / tool-driven" design, capable of handling complex, unexpected kitchen situations.

### Module 1: Edge-Cloud Collaboration and Edge-Side Audio Preprocessing (Edge AI & Local VAD)

Top-tier companies place significant emphasis on conserving compute resources and system performance in extreme physical environments (such as kitchen noise). All noise suppression and filtering should not be entirely delegated to cloud-based LLMs.

- **Technology**: WebAssembly (Wasm) + Silero VAD (lightweight on-device voice activity detection model)
- **Pain point**: Traditional volume-threshold detection misinterprets chopping sounds or range hood fan noise as user commands, causing frequent transmission of invalid audio, consuming enormous bandwidth and LLM tokens, and making the system "speak gibberish."
- **Implementation**: Load the Silero VAD Wasm module in the frontend browser/mobile client. The model runs locally on the device, specifically distinguishing human voice from background noise. Only when the on-device model determines "valid human speech" is the FastRTC data stream opened to upload audio frames to the Python backend.

### Module 2: Dynamic Multi-Agent Collaboration and Tool Calling (Multi-Agent & Tool Calling)

Abandon the rigid practice of "drawing cooking steps into LangGraph topology"; **graph topology represents cognitive capability and routing; State represents recipes and progress.**

- **Technology**: LangGraph (fixed topology: classification / tool execution / optional sub-capabilities) + **Native Tool / Function Calling**
- **Pain point**: Users cooking are highly likely to deviate from the planned recipe (e.g., missing ingredients, operational errors, last-minute recipe switch). Using "changing graph nodes" to express business changes leads to topology bloat, state lock-in, and deadlocks.
- **Implementation**: Build the main reasoning flow in LangGraph. Abstract all kitchen operations as **independently callable tools** (e.g., `search_substitute_ingredient`, `recalculate_timer`, `switch_recipe`, `adjust_recipe_for_error`). When the LLM detects a deviation or anomaly, it intercepts the normal "advance current step only" path and **executes external functions via Tool Calling**; tool outputs are used to **dynamically update context variables in the global State** (recipe name, step index, hint fields, etc.), while **the underlying graph nodes and edges remain static**, thereby avoiding logic deadlocks caused by ad-hoc requirements.

### Module 3: Async Architecture for Zero-Perceived-Latency (Zero-Perceived-Latency Design)

Addresses the physical latency inevitably introduced by Tool Calling, demonstrating exceptional engineering control over user experience (UX).

- **Technology**: Semantic Routing + Async Streaming + Optimistic Prefetching
- **Pain point**: Complex agent chains and database lookups introduce 1–3 seconds of physical latency, causing severe "dead silence" in purely voice-based interactions.
- **Implementation**:
  - **Fast/slow path routing**: Build an intent classifier. Basic instructions take the "fast path" (direct real-time audio interaction with the multimodal LLM); complex queries (requiring database lookup or plan modification) take the "slow path" (awakening the background Agent).
  - **Async bridge phrases**: When a request enters the slow path, the system triggers a pre-recorded audio phrase within 500 ms (e.g., "Sure, let me look up a remedy for you…"), masking the actual time spent by the background Agent querying the database.
  - **State prefetching**: Use LangGraph to predict what problems the user may encounter next and proactively inject relevant cooking knowledge into the current LLM's context cache, converting some future "slow path" requests into "fast path."

### Module 4: External Knowledge Base and Retrieval Augmentation (RAG & Vector Database)

Transform the general-purpose LLM into a domain-specific vertical system with professional knowledge, eliminating hallucination.

- **Technology**: Milvus Lite / Qdrant (lightweight vector database) + Text Embeddings
- **Pain point**: The LLM's built-in cooking knowledge may be inaccurate, or it may hallucinate when faced with specific high-rated recipes, providing incorrect heat or ratio guidance.
- **Implementation**: Chunk and vectorize professional cooking guides and recipe-specific FAQs into the database. When a user asks "what if I don't have basil?", the Agent retrieves the vector database via tool call, extracts genuine substitution options, then generates a voice response — ensuring food safety and absolute operational accuracy.

### Module 5: Industrial-Grade Observability and Evaluation System (Observability & LLM-as-a-Judge)

Demonstrates professional competence in system maintenance and iteration — a core differentiator for senior engineering roles.

- **Technology**: LangSmith / Phoenix + custom eval scripts
- **Pain point**: In black-box LLM interactions, it is impossible to pinpoint high-latency nodes or quantify improvements in error tolerance after prompt changes.
- **Implementation**:
  - **Distributed tracing**: Record every LangGraph state machine transition, tool call inputs/outputs, latency, and RAG hit rate.
  - **Offline evaluation**: Build a test set containing 100 types of kitchen emergencies (e.g., unclear speech, loud background noise, incorrect operations). Use a standalone, higher-capability offline LLM (e.g., GPT-4o or Gemini 1.5 Pro) as a judge to batch-evaluate the system's handling accuracy, producing quantifiable iteration metrics.
