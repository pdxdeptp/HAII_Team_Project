# Cooking Voice Assistant

An end-to-end voice-driven cooking assistant: **Browser WebRTC + FastRTC + FastAPI**, with speech understood and responded to in real time via **Gemini Multimodal Live**. From Phase 2 onward, **LangGraph** manages recipe state, tool calls, and optional RAG on the server side.

## Walkthrough Video Link
https://drive.google.com/file/d/1jn1-XJPyFODIUZPwpGhQ19QfGzYY4_Cq/view?usp=sharing

---

## Course Project Notes

### Open-Source References 

This project was built from scratch with Cursor. No open-source code was directly imported or copied. The following repositories were used as architectural references and design inspiration only:

| Reference | Used for |
|-----------|----------|
| [SimonIyamu/Remy-Your-cooking-voice-assistant](https://github.com/SimonIyamu/Remy-Your-cooking-voice-assistant) | Visual design concepts for VAD state indicators and voice console UI layout |
| [enricollen/fastRTC-voice-agent](https://github.com/enricollen/fastRTC-voice-agent) | Reference pattern for bridging FastRTC with a Python backend and Gemini |
| [OmNagvekar/Chef-agent](https://github.com/OmNagvekar/Chef-agent) | Reference for LangGraph fixed-topology + tool calling architecture (cooking state as data, not nodes) |

---

### Design Decisions Influenced by the Class

**1. Cooking state tracks time, not just step index (Guideline #3 — Time services based on context)**

A naive implementation would simply advance a step counter when the user says "done." Instead, the system maintains a live model of elapsed time within each step. When the user said *"Done. What's next?"* at the 2-minute mark of a 15-minute marination step, the system correctly responded: *"We're still marinating the chicken for about 15 minutes."* This required treating timing as a first-class state field, not an afterthought.

**2. Tiered crisis advice under uncertainty (Guideline #10 — Scope services when in doubt)**

When the user reported the chicken "might be a little bit overcooked," the system did not know the true severity. Rather than committing to one course of action, it gave two distinct paths based on actual severity: *"If it's badly burnt, discard those pieces. If only slightly browned, lower the heat and proceed."* This scoping design — withhold a definitive directive until severity is known — was a direct application of Guideline #10.

**3. Persistent safety advocacy (Guideline #16 — Convey the consequences of user actions)**

When the user repeatedly insisted on eating completely burnt, bad-smelling food, the system refused three times, each time naming specific consequences: health risk, bitter taste, ruined meal. A purely compliant assistant would have capitulated. The decision to treat consequence communication as a *core responsibility rather than optional politeness* — and to hold that position across multiple turns — was directly informed by Guideline #16.

---

### Pilot User Study Insights

**1. Users naturally attempt to skip steps before the system is ready.**
The user instinctively said *"Done"* before the marinade timer had elapsed. This confirmed that the system cannot rely on users to pace themselves — it must actively track timing state and gate step advancement accordingly.

**2. Ingredient gaps surface as casual mid-flow remarks, not formal requests.**
The user mentioned a missing ingredient in passing (*"I think I don't have light soy sauce"*) while continuing to prep other things. If the system required an explicit "please substitute X," this moment would have been missed. The system must detect substitution needs from conversational context, not structured input.

**3. Proactive parallel-task suggestions during wait windows are welcomed.**
Rather than leaving the user idle during the 15-minute marination wait, the system suggested prepping aromatics and the sauce. The user immediately engaged with these suggestions. This validated the design decision to make the system coach-like and proactive, rather than reactive.

**4. Food safety boundaries must be explicit, repeated, and held.**
When the user tried to rationalize eating burnt food (citing food-waste concerns), a single soft warning was insufficient. The study confirmed that safety-critical advice must be stated clearly, reinforced across multiple turns, and not abandoned when the user pushes back. The final implementation reflects this by maintaining the safety position through three successive refusals.

---

## Tech Stack

| Layer | Technology |
|-------|------------|
| Frontend | React 19, Vite 8, FastRTC client, Silero VAD (`@ricky0123/vad-web`) |
| Backend | Python 3.11+, FastAPI, FastRTC, `google-genai`, LangGraph, LangChain Core |
| Real-time voice | Gemini Multimodal Live (native audio in/out) |

- **Frontend**: React 19 + Vite app with Silero VAD gated microphone (`gatedMic.ts`), three-channel waveform visualizer, uplink status bar, and a full recipe library UI (`src/kitchen/`)
- **Backend**: FastAPI server with FastRTC WebRTC integration, Gemini Multimodal Live bidirectional audio streaming, and 20+ REST endpoints
- **LangGraph cooking agent**: Fixed-topology state machine (`graph.py`) with intent classification, mishap detection, keyword-based and LLM-based tool routing, and slow/fast path coordination
- **Recipe Library**: Full CRUD API + AI-powered recipe generation and refinement via Gemini (`recipe_ai.py`, `recipe_files.py`, etc.)
- **RAG (in-process)**: Keyword-scored retrieval (`knowledge_retrieval.py`) with optional Gemini embedding layer (`knowledge_embed.py`); no external vector database
- **Observability**: LangSmith tracing integration with `@traceable` spans and `RunnableConfig` metadata
- **Evaluation**: Gold-standard regression harness (`eval_judge_runner.py`) with optional LLM-as-judge scoring


## Quick Start

### Prerequisites

- **Node.js** (20+ recommended) and **npm**
- **Python 3.11+**
- **Google AI Studio / Gemini API Key** (write to `backend/.env`, do not commit)

### 1. Backend

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
# Edit .env — at minimum set GEMINI_API_KEY (or GOOGLE_API_KEY)
.venv/bin/uvicorn main:app --host 127.0.0.1 --port 8000
```

Health check: <http://127.0.0.1:8000/health>  
Voice WebRTC mount path: `/voice` (provided by FastRTC).

### 2. Frontend

```bash
cd frontend
npm install
cp .env.example .env.local   # optional; defaults to port 8000
npm run dev
```

Dev server is typically at <http://127.0.0.1:5173>. Backend CORS allows `localhost:5173` and `127.0.0.1:5173`.

### 3. Running Together

1. Start the backend first, then the frontend.
2. Connect the microphone in the browser and verify low-latency voice interaction with the model.
3. Cooking logic is controlled by environment variables — see `backend/.env.example` for details.

## Repository Structure

```
Cooking_Assistant/
├── backend/          # FastAPI, Gemini Live, LangGraph, cooking_agent (incl. recipe library)
├── frontend/         # Vite + React voice console + recipe library UI (src/kitchen/)
├── docs/             # Architecture and development plan
├── playground/       # Standalone experiment scripts (not part of the main app)
├── demo_analysis.md  # Demo interaction analysis (HCII guidelines mapping)
└── README.md         # This file
```

## Documentation

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — Layered architecture, fast/slow path, RAG, LangSmith, directory layout
- [docs/DEVELOPMENT_PLAN.md](docs/DEVELOPMENT_PLAN.md) — Phase goals, implemented features, environment variables and API index
- [backend/README.md](backend/README.md) — Backend commands, testing, LangGraph Studio
- [frontend/README.md](frontend/README.md) — Frontend build and environment variables

## Testing

```bash
cd backend
source .venv/bin/activate
pytest
```

Some integration tests require a valid API key — see individual test files for details.

## Security Notes

- **Do not** commit `.env`, API keys, or LangSmith credentials to Git.
- Use only `*.example` files as templates; each team member maintains their own `backend/.env` and `frontend/.env.local`.


## Contribution:

Chyi-Jiunn: Defined the project concept and user scenarios, co-designed the system architecture, authored the project report documentation, and led the presentation.

Bowen: Co-designed and implemented the system backend API, real-time audio pipeline, LLM agent, and frontend voice interface, and led the pilot study.
