# 烹饪语音助手 — 架构真理源（Source of Truth）

本文档定义本工业级 Demo 的技术栈、分层边界与演进计划。后续实现与评审均以本文为准；如有变更，须先更新本文再改代码。
详细的阶段性开发步骤与模块落地指南，请参考 docs/DEVELOPMENT_PLAN.md

## 1. 项目目标（Phase 1 MVP）

建立端到端可演示的「语音进 → 低延迟双向音频 → 多模态推理 → 语音出」闭环，并为后续 RAG、可观测性与快慢轨分流预留清晰扩展点。

## 2. 核心技术栈与三层架构

| 层级 | 职责 | 技术选型 |
|------|------|----------|
| **前端（Client）** | 采集/播放音频、边缘侧语音活动检测与降噪、WebRTC 建连与 UI | React、HTML5、**WebRTC**；**Silero VAD** 经 **`@ricky0123/vad-web`**（ONNX + onnxruntime-web）在浏览器侧门控上行，并带门控前后波形与上行状态指示 |
| **传输层（Transport）** | 全双工、低延迟音频流中继与信令配合 | **FastRTC**（与后端 FastRTC 栈对齐，负责媒体路径与实时性） |
| **中间件 / 业务大脑（Middleware）** | 会话状态、工具调用编排、路由与业务策略 | **Python（asyncio）** + **LangGraph**。采用 **Agentic Tool-Calling（ReAct）** 架构：**LangGraph 的图拓扑固定不变**，节点严格抽象为「认知功能」（如意图分类器、工具执行器），**严禁**将具体烹饪步骤（如「切洋葱」）建模为图节点。所有业务状态（当前菜谱、步骤进度等）统一放在 **State Payload（JSON 形态）** 中，由大模型经 **原生 Tool Calling** 调用后端工具函数动态读写与覆写。 |
| **推理引擎（AI Engine）** | 端到端语音理解与生成 | **Gemini Multimodal Live API**（直接语音交互，减少自建 ASR/TTS 链路的复杂度与延迟） |

**依赖关系（逻辑自上而下）：**  
Client ↔ Transport ↔ Middleware ↔ AI Engine（Middleware 持有与 Gemini Live 的会话与鉴权，不将密钥暴露给浏览器）。

**区分业务数据与控制流：** 菜谱步骤、食材列表等是 **状态字段**，不是 LangGraph 里的「一步一个节点」。参考 **Chef-agent** 类实践时，应理解为：**固定拓扑的工作流 + 工具（Tools）+ 外部知识存储（如其 Neo4j 知识图谱）** 共同承载菜谱数据与动态更新，而不是把「切洋葱 → 炒牛肉」画成物理图节点。

## 3. 快慢轨分流机制（设计约束）

为同时满足「极低延迟的语音对话」与「可接受延迟的复杂任务」，采用双轨策略：

- **快轨（Hot path）**  
  - 路径：浏览器 WebRTC 上行 → FastRTC → Middleware 轻量逻辑 → Gemini Multimodal Live。  
  - 目标：对话连贯性、打断与 barge-in 友好；避免在热路径上做重检索或长链路工具编排。  
  - Silero VAD（Wasm）仅在客户端侧抑制静音/噪声段的上传，减轻快轨负载。

- **慢轨（Cold path）**  
  - 路径：经 **意图分类 / 路由节点** 判定为「需检索 / 需多步规划 / 需外部 API」的请求，进入 **拓扑固定的** LangGraph 流程（工具调用、检索、写记忆等认知节点）；菜谱进度本身仍只在 **State** 中更新。  
  - 结果通过约定通道合并回会话（例如结构化摘要再交给 Live 会话播报，或异步推送前端状态；具体合并策略在实现阶段在本文第 5 节补充版本号）。

- **原则**  
  - 快轨默认不阻塞在慢轨；慢轨结果需有超时与降级（例如返回简短口头说明「正在查菜谱」）。  
  - 分类与路由负责把请求交给合适的 **工具与节点**，图拓扑保持稳定，便于测试与观测（LangSmith 等）。

- **当前实现（Middleware）**  
  - **`cooking_agent/slow_track_router.py`**：在 **`COOKING_SLOW_PATH_GATE=1`**（默认）且 **`COOKING_TOOL_ROUTER_LLM=1`** 时，仅当 **`needs_slow_track`** 为真才调用 Tool Router LLM；否则跳过 Router，避免「同一句既快答又长答」。判定顺序：关键词 / 部分转写（可配置 debounce）→ 可选小模型 JSON（**`COOKING_SLOW_ROUTER_USE_LLM`**）。  
  - **`GeminiLivePassthroughHandler`**：需要慢轨时经 **`send_realtime_input`** 下发 **`[慢轨]`** 行（**`format_slow_track_hold_message`**），引导 Live 本回合只输出短填充语；LangGraph 仍照常跑，结果仍经 **`[菜谱状态]`** 等通道对齐。  
  - **`POST /api/cooking/simulate`** 返回 **`needs_slow_track`**、**`slow_path_gate`** 便于联调。  
  - **产品预期**：上述为 **指令层** 协调；若模型在收到 **`[慢轨]`** 前已从音频起话，仍可能出现极短抢先语音，属 Live 双通道时序限制。

- **原生 Live 工具（可选）**  
  - 环境变量 **`COOKING_LIVE_NATIVE_TOOLS=1`** 时，在 **`live.connect`** 的 **`tools`** 中注册与 **`cooking_tools`** 一致的函数声明；服务端下发 **`tool_call`** 时，中间件 **`apply_cooking_tool`** 更新 State，再 **`send_tool_response`** 把结构化 **`session`** 快照交回模型，由其生成**一条**连贯语音（是否严格先于语音由模型与 API 行为决定，非客户端可完全保证）。  
  - 此模式下 Live 热路径**不再**调用独立的 **`generate_content`** Tool Router，也**不**发 **`[慢轨]`**；LangGraph 仍跑 mishap / tool hints，但**跳过**与 Live 工具重复的换菜 utterance 与关键词推进，避免双轨重复改 State。

## 4. RAG（检索增强生成）计划

- **目标**：在慢轨中提供菜谱步骤、食材替代、安全提示（过敏、生熟）等可引用知识，减少幻觉。  
- **数据形态（规划）**：文档块 + 元数据（菜系、标签、来源）；向量库与解析管道部署在 Middleware 侧或可内网访问的服务，**不向浏览器暴露索引凭证**。  
- **接入点**：LangGraph 子图中独立节点（ingest/query/rerank），由 Supervisor 在「知识密集型」意图下切入。  
- **与 Live 的关系**：检索结果经压缩与引用片段校验后再进入模型上下文或用于生成播报稿，避免过长上下文拖慢快轨。  
- **已落地（v0 + v1）**：`backend/data/knowledge/kitchen_snippets.json` + `cooking_agent/knowledge_retrieval.py`（**关键词命中计分**）；**`COOKING_KNOWLEDGE_EMBED=1`** 时 `cooking_agent/knowledge_embed.py` 用 **Gemini `embed_content`** 在进程内缓存块向量并与关键词分**合并排序**（仍无外部向量库）。`COOKING_KNOWLEDGE_RAG=1` 时 `tool_hints` 走检索；`GET /api/cooking/knowledge/search` 供调试。

## 5. LangSmith 可观测性计划

- **范围**：LangGraph 各认知节点、意图/路由决策、工具调用与错误；可选关联会话 ID 与匿名化用户标识。  
- **目标**：延迟分布、失败率、路由命中率、RAG 命中率与空检索比例；支持回放与 Prompt/图版本对比。  
- **实施要点**：在 Middleware 中统一配置追踪与采样率；密钥来自环境变量；**禁止**将追踪密钥下发至前端。  
- **已落地（Phase 2 图）**：`backend/cooking_agent/tracing.py` 在加载 `.env` 后调用 `init_langsmith_tracing()`；`LANGCHAIN_TRACING_V2=true` 且配置 `LANGCHAIN_API_KEY`（或 `LANGSMITH_API_KEY`）后，LangGraph 的 `astream` / `ainvoke` 通过传入的 `RunnableConfig`（tags、metadata、run_name）将烹饪图运行上报至 LangSmith（项目名默认 `LANGCHAIN_PROJECT=cooking-assistant`）。metadata 另含 **`llm_tool_router_*`**（Live 与 simulate）。**`maybe_route_tools_via_llm`** 使用 LangSmith **`@traceable(name="cooking_llm_tool_router")`**，在总 run 下形成子链 span（需 tracing 开启）。  
- **LangGraph Studio（本地）**：`backend/langgraph.json` 将图 id `cooking` 指向 `cooking_agent/studio_graph.py:graph`（与生产同源 `build_cooking_graph()` 编译结果）。在 `backend/` 执行 `pip install 'langgraph-cli[inmem]'` 后运行 `langgraph dev`，按 CLI 输出的 Studio URL（`baseUrl` 指向本机 API）打开图调试界面。

## 6. 安全与配置（跨层）

- 所有 API 密钥、Gemini 与 LangSmith 凭据仅存在于服务端环境或密钥管理服务。  
- WebRTC 信令与 TURN/STUN 配置通过受控端点下发，遵循最小权限。  
- 输入校验、速率限制与错误消息脱敏由 Middleware 强制执行（与 `.cursor/rules` 中安全规范一致）。

## 7. 仓库布局（Phase 1 闭环 + Phase 2 入口）

- `frontend/`：Vite + React；`src/voice/`（`gatedMic.ts` Silero 门控、`VoiceConsole.tsx`、`UplinkStatusBar.tsx`、`WaveformStrip.tsx`）、`src/webrtc/fastrtcClient.ts`。  
- `backend/`：FastAPI（`GET/PUT /api/cooking/recipe`、`GET /api/cooking/tools`、`GET /api/cooking/recipe-catalog`、`GET /api/cooking/knowledge/search`、`GET /api/cooking/sessions`、`GET /api/cooking/user/{user_id}/sessions`、`GET /api/cooking/session/{webrtc_id}`、simulate）；**`python -m cooking_agent.eval_judge_runner`**（金标准 + 可选 `--llm-judge`）；`gemini_live_handler.py`（`webrtc_id` → `session_store` 独占状态；Live 转写 → 可选 **`tool_call_router`**（`COOKING_TOOL_ROUTER_LLM`）与可选 **`COOKING_TOOL_ROUTER_FILLER_TEXT`** → LangGraph → `[菜谱状态]` / `[纠错]`；换菜时强同步 + 本地 `system_prompt` 刷新）；`cooking_agent/`（`intent_classifier`、`tool_call_router`、`knowledge_retrieval`、`recipe_catalog`、`cooking_tools` / `state_tools`、`session_store`、用户进度 `persistence` v2、`graph` 固定拓扑含 `resolve_recipe_intent`、`studio_graph.py`、`recipe_store`）；`data/knowledge/`；`langgraph.json` + `pyproject.toml`（Studio / 可编辑安装）；`recipes/*.json`。  
- `backend/tests/`：`test_audio_utils.py`、`test_audio_pipeline.py` 等。  
- `docs/`：本文件与 `DEVELOPMENT_PLAN.md`。

**外部参考（不克隆进仓库）：** 为避免第三方完整源码进入工作区、污染 Cmd+Enter 代码库检索与上下文，**禁止**在本仓库内物理存放大型参考项目。需要对标实现时，在 Composer 中使用 **@Web** 或粘贴具体文件/提交级 **GitHub 链接** 按需查阅，例如（仅作书签，非依赖）：  
[Remy（UI）](https://github.com/SimonIyamu/Remy-Your-cooking-voice-assistant) · [fastRTC-voice-agent（音频流）](https://github.com/enricollen/fastRTC-voice-agent) · [Chef-agent（图逻辑）](https://github.com/OmNagvekar/Chef-agent)

---

**文档版本**：1.1（Gemini 嵌入 RAG v1 进程内；eval_judge_runner + judge_criteria_zh；Tool Router `@traceable` 子链）  
**最后更新**：以仓库内 git 或人工修订为准。
