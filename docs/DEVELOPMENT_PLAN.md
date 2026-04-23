
烹饪语音助手 技术开发计划
一、 系统架构设计
本系统采用 前端音频流媒体 + Python 中间件 + 多模态大模型 API 的三层架构，以确保交互的极低延迟与强上下文管理能力。
模块核心技术栈核心职责参考开源项目前端 (Client)React / HTML5, WebRTC麦克风状态可视化、VAD（静音检测）、建立实时音频通道Remy UI传输层 (Transport)FastRTC提供 Browser 与 Python Server 之间的低延迟全双工音频流fastRTC-voice-agent业务大脑 (Middleware)LangGraph, Python (Asyncio)固定拓扑的认知节点 + State 中的菜谱进度 + Tool Calling；偏离场景通过工具更新状态而非改图结构Chef-agent（工作流+工具+图谱，非「一步一节点」）推理引擎 (AI Engine)Gemini Multimodal Live API核心的多模态语音理解与生成，实现端到端直接交互无（官方 API）
二、 开发阶段规划
Phase 1: 基础设施搭建 —— 跑通“端到端”音频流
目标： 实现用户说话，前端采集，后端透传，大模型直接语音回复的最小可行性闭环（MVP）。

前端剥离与改造：提取 Remy-Your-cooking-voice-assistant 的 UI 界面（如麦克风发光、倾听状态切换）。
集成 FastRTC：参考 fastRTC-voice-agent，在前端和 Python 后端之间建立 WebRTC 通道。
对接大模型实时 API：在 Python 后端使用 WebSocket 连接支持原生音频流的多模态 API。
数据流打通：将 FastRTC 接收到的前端音频数据帧，无缝 Forward 给 API；将 API 返回的音频流，直接扔回给 FastRTC 播放。
避坑指南：这一步先不要加任何菜谱逻辑，纯粹测试“我说一句，AI 秒回一句”的低延迟体验。

**Phase 1 完成情况（仓库当前）**

| 层级 | 已落地 |
|------|--------|
| 后端 | FastAPI；FastRTC `Stream` 挂载 `/voice`；`GeminiLivePassthroughHandler` 与 Gemini Multimodal Live 双向音频；`audio_stream_end`、上行 RMS 与可调 `GEMINI_LIVE_*` 环境变量；`GET /health`；CORS 开发源 |
| 前端 | Vite + React；FastRTC 信令客户端；**Silero VAD**（`@ricky0123/vad-web`）门控 uplink；门控前/门控后/远端三条波形；**上行状态条**（绿/灰点 + 门控后 RMS）；可关闭 VAD 做直通对比；`VITE_API_BASE` |
| 测试 | `pytest`：`audio_utils`、WebRTC 流水线等（`backend/tests/`） |
| 本地运行 | 后端：`cd backend && .venv/bin/uvicorn main:app --host 127.0.0.1 --port 8000`（勿依赖全局 `uvicorn`）；前端：`cd frontend && npm run dev` |

Phase 2: 业务逻辑注入 —— 组装 LangGraph 大脑
目标： 让系统不仅能聊天，还能记住菜谱并处理突发状况；**架构上**与「一步一个 LangGraph 节点」彻底脱钩。

**构建数据驱动的全局状态（State-Driven Context）：** 废弃将菜谱解析为 **物理图节点**（如「切洋葱 → 炒牛肉」各占一节点的有向图）的做法。定义全局 **`AgentState` / 烹饪状态** 对象，仅承载抽象数据（例如 `{"current_recipe": "番茄炒蛋", "step_index": 2, …}`）；步骤列表、食材等均为 State 内的字段，随工具执行与模型决策被覆写。

**引入原生工具调用（Tool Calling）：** 将可执行的厨房侧能力抽象为独立 Python 工具（例如 `switch_recipe(new_recipe_name)`、`recalculate_substitute(ingredient)`、`advance_step()`、`record_mishap(...)`）。由大模型在需要时 **自主选择并调用** 工具，工具返回值写回 State。

**动态路由与状态覆写（目标流）：**
1. 用户输入（转写文本）进入 **Intent Classifier（分类节点）**，区分「顺从当前步骤 / 推进 / 偏离或异常」等。
2. 若发生 **偏离**（例如「我要改做海鲜饭」），路由至 **Tool Caller** 路径，由模型决定调用 `switch_recipe("海鲜饭")` 等工具。
3. 工具执行结果 **直接覆写** 全局 State（如 `current_recipe` 更新、`step_index` 归零、必要时加载新步骤列表）。
4. 通过 **`send_realtime_input` 注入同步行**、会话级上下文刷新或（若 API 支持）**Context / System 指令重置**，使 Gemini Live 侧与最新 State 一致，避免旧系统提示把模型锁死在上一道菜。

**容错（Design for Failures）：** 失误类意图仍通过分类 + 工具（或专用补救工具）更新 `pending_hint` 等 State 字段，并以 `[纠错]` 等通道注入 Live；**不在 LangGraph 中为每一类错误增加永久拓扑分支**，以免图爆炸。

**与当前仓库实现的差距（诚实标注）：** `cooking_agent/graph.py` 已采用 **固定拓扑**（`resolve_recipe_intent` → 关键词推进 → mishap → 工具提示桩），菜谱与进度仅在 **State** 中；换菜由目录匹配 + `send_realtime_input` 注入 `[菜谱状态]`（及 handler 内 `system_prompt` 字符串刷新）对齐 Live，避免锁死在上一道菜。**`cooking_agent/cooking_tools.py`** 提供 **工具名 + JSON Schema + `apply_cooking_tool`**；**`tool_call_router.py`** 在 **`COOKING_TOOL_ROUTER_LLM=1`** 时对转写走 **`generate_content` function calling** 再合并 State，并与确定性图前后串联。热路径默认仍以 **确定性** `state_tools` 为主。**快慢轨协调（已实现）**：**`COOKING_SLOW_PATH_GATE=1`（默认）** 时，Tool Router 仅在 **`slow_track_router`**（关键词 + 可选 **`COOKING_SLOW_ROUTER_USE_LLM`**）判定「需要慢轨」后执行；并通过 **`[慢轨]`** 注入行让 Live 本回合先说短填充语（如 **`COOKING_SLOW_HOLD_EXAMPLE_PHRASE`**），再依赖 **`[菜谱状态]`** 等同步。**局限**：无法从协议层禁止 Live 在收到文本前已开始的语音；真·「慢轨完成前不出完整答」需产品层中断或上行门控等。**尚未**：外部向量库（Milvus/Qdrant）；多用户侧策略见第 8 步 API（单进程内索引）。

**Phase 2 当前迭代（进行中）**

1. **已完成第一步**：`backend/cooking_agent/` — 内存菜谱状态 + LangGraph 最小图（步骤推进占位逻辑）；`POST /api/cooking/simulate` 供联调与自动化探针（不经过 WebRTC）。
2. **已完成第二步**：Gemini Live 开启 `input_audio_transcription`；转写定稿后 `ainvoke` 图；若 `current_step_index` 变化则 `send_realtime_input(text=…)` 注入 `[菜谱状态]` 同步行（避免与 `system_instruction` 热更新 API 缺失强耦合）。环境变量 `COOKING_LIVE_AGENT=0` 可关闭整条链路。
3. **已完成第三步（本轮）**：菜谱模板线程安全存储；`GET/PUT /api/cooking/recipe`；可选 `COOKING_RECIPE_PATH` 指向 JSON 文件；LangGraph 增加 `classify_mishap` 节点（关键词路由占位），经 `pending_model_hint` + `[纠错]` 文本注入 Live；`recipes/*.json` 示例。
4. **已完成第四步**：`cooking_agent/intent_classifier.py` — **`.env` 中 `COOKING_INTENT_MODEL`** 可手动指定小模型（未设时默认 `gemini-3-flash-preview`）做 mishap JSON 分类与 `remediation_zh`；失败或无密钥时回退关键词；`COOKING_INTENT_USE_LLM=0` 可全离线。`session_store` 按 **`webrtc_id`** 隔离会话状态（`ensure_session` / `release_session`），与 FastRTC `current_context` 对齐；`GET /api/cooking/sessions`、`GET /api/cooking/session/{id}` 调试；`simulate` 可带 `webrtc_id` 对已存在会话做只读分叉推演（不写回 Live）。
5. **已完成第五步**：用户进度 **v2 快照**（`persist_version:2`，含 `step_labels` / `steps_detail` / `ingredients`）：换菜后 `save_progress` 仍可恢复；`POST /api/cooking/bind` + `ensure_session` 合并磁盘状态。`GET /api/cooking/tools`（工具定义）、`GET /api/cooking/recipe-catalog`（目录菜名列表）；`tool_advance_step_explicit`、`tool_switch_recipe_by_title` 在 `state_tools` / `apply_cooking_tool` 中可用。
6. **已完成第六步（可选慢路径）**：环境变量 **`COOKING_TOOL_ROUTER_LLM=1`** 时，在 Live 与 **`POST /api/cooking/simulate`**（`llm_tool_router` 可覆盖）上，于 LangGraph 之前对转写调用 **`generate_content` + function calling**，经 **`apply_cooking_tool`** 写回 State（默认仅 `switch_recipe_*`，`COOKING_TOOL_ROUTER_ALLOW_ADVANCE=1` 才含 `advance_cooking_step`，避免与关键词推进重复）。模型 id：**`COOKING_TOOL_ROUTER_MODEL`**，未设时回退 **`COOKING_INTENT_MODEL`** 再回退代码默认。
7. **已完成第七步（RAG v0 + 评测骨架 + 慢路径填充）**：**`COOKING_KNOWLEDGE_RAG=1`** 时替代类问句优先走 **`data/knowledge/kitchen_snippets.json`** 关键词检索（`knowledge_retrieval.py`），再回退原字典；**`GET /api/cooking/knowledge/search`** 联调；**`tests/fixtures/cooking_eval_gold.json`** + **`test_cooking_eval_gold.py`** 离线金标准回归；**`COOKING_TOOL_ROUTER_FILLER_TEXT`** 在启用 Tool Router 时于 LLM 调用前注入 **`[步骤提示]`**；**`COOKING_PROMPT_BREVITY`** 收紧 Live system 指令字数偏好。
8. **已完成第八步（可观测性 + 多连接索引）**：图运行日志 **`package_run_for_client`** 附带 **`llm_tool_delta`** / **`tool_router_checked`** 与摘要行；JSONL **`graph_run`** 增加 **`llm_tool_router_keys`**；LangGraph **`RunnableConfig.metadata`** 含 **`llm_tool_router_*`**（Live 与 simulate）；**`GET /api/cooking/user/{user_id}/sessions`** 列出当前进程内仍活跃且已 bind 的 **`webrtc_id`**；前端 Live 调试面板展示 router 增量。
9. **已完成第九步（嵌入 RAG v1 + 裁判脚本 + LangSmith 子链）**：**`COOKING_KNOWLEDGE_EMBED=1`** 时用 **Gemini `embed_content`** 建**进程内**文档向量并与关键词命中**加权合并**（无 Milvus）；**`GET /api/cooking/knowledge/search`** 返回 **`knowledge_embed_enabled`**；**`cooking_agent/eval_judge.py`** + **`python -m cooking_agent.eval_judge_runner`**（可选 **`--llm-judge`**，夹具字段 **`judge_criteria_zh`**）；**`@traceable`「cooking_llm_tool_router」** 包裹 **`maybe_route_tools_via_llm`**（LangSmith 子 run）。
10. **下一步**：向量库持久化 / 多副本共享、RAG 独立 LangSmith 节点、厨房噪声 Phase 3 专项调参。

Phase 3: 厨房场景深度优化 (Tuning & Edge Cases)
目标： 解决厨房高噪音与 AI 废话过多的问题 。

前端 VAD 阈值调优：Phase 1 已接入 Silero 门控与可关 VAD；本阶段针对切菜/抽油烟机等场景调模型与门控参数（并与后端 `GEMINI_LIVE_ACTIVITY_RMS` 等协同），减少误触发与无效上行。
System Prompt 强干预：在所有传递给大模型的上下文中，强行注入简洁性指令（例如：“你是一个厨房助手，回复必须在15个字以内，严禁解释原理，直接下达指令”），强制控制输出长度 。
三、 核心参考代码库 (Repositories)
你可以直接 Fork 或 Clone 以下项目提取所需模块：

前端交互与 UI 参考
项目名: SimonIyamu/Remy-Your-cooking-voice-assistant
链接: https://github.com/SimonIyamu/Remy-Your-cooking-voice-assistant
提取重点: React 前端组件、麦克风状态管理的 Hook。
菜谱状态管理与图逻辑参考
项目名: OmNagvekar/Chef-agent
链接: https://github.com/OmNagvekar/Chef-agent
提取重点: **LangGraph 固定工作流 + Tool Calling + 外部知识存储（如其 Neo4j）** 的协作方式；进度与菜谱内容为 **状态与图谱数据**，而非「每个烹饪步骤一个 LangGraph 节点」。按需剥离时可用内存字典或 SQLite 替代 Neo4j 以降低延迟，但勿把业务步骤误建成图拓扑。
低延迟音频流媒体参考
项目名: enricollen/fastRTC-voice-agent
链接: https://github.com/enricollen/fastRTC-voice-agent
提取重点: 前后端建立 WebRTC 通道的核心样板代码。
Phase 2：烹饪智能体架构演进
核心目标与架构原则
Phase 1 阶段（开源项目融合）解决了基础的音视频通道和数据流转问题，构建了 MVP（最小可行性产品）。Phase 2 的核心目标是系统鲁棒性与智能体深度，通过引入边缘计算、异步流控制、多智能体路由以及可观测性体系，将系统从「业务步骤与 LangGraph 拓扑错误耦合」的脚本式助手，升级为「固定认知拓扑 + State / 工具驱动」、能应对复杂厨房突发状况的工业级智能体。
模块 1：端云协同与边缘侧音频预处理 (Edge AI & Local VAD)
大厂极其看重对计算资源的节约以及极端物理环境（如厨房噪音）下的系统表现。所有的降噪和拦截不应全权交由云端大模型处理。

技术选型：WebAssembly (Wasm) + Silero VAD (轻量级端侧语音活动检测模型)
设计痛点：传统的音量阈值检测会把切菜声、抽油烟机声误认为用户指令，导致频繁发送无效音频，消耗极大带宽与大模型 Token，并造成系统“胡言乱语”。
工程落地：在前端浏览器/移动端加载 Silero VAD 的 Wasm 模块。该模型在本地设备运行，专门区分人声与背景噪音。只有当端侧模型判定为“有效人声”时，才打通 FastRTC 的数据流，向后端 Python Server 上传音频帧。
模块 2：动态多智能体协作与工具调用 (Multi-Agent & Tool Calling)
摒弃「把烹饪步骤画进 LangGraph 拓扑」的死板做法；**图拓扑表示认知能力与路由，State 表示菜谱与进度**。

技术选型：LangGraph（固定拓扑：分类 / 工具执行 / 可选子能力）+ **Native Tool / Function Calling**
设计痛点：用户在做饭时极易偏离既定菜谱（如食材缺失、操作失误、临时换菜）。若用「改图节点」表达业务变化，会导致拓扑膨胀、状态锁死与死循环。
工程落地：在 LangGraph 中构建主控推理流。将所有厨房操作抽象为 **独立可调用工具**（如 `search_substitute_ingredient`、`recalculate_timer`、`switch_recipe`、`adjust_recipe_for_error`）。当大模型识别到偏离或异常时，拦截常规「仅推进当前步」路径，**通过 Tool Calling 执行外部函数**；工具的输出用于 **动态更新全局 State 中的上下文变量**（菜谱名、步骤索引、提示字段等），**底层图节点与连线保持静止**，从而避免临时需求导致的逻辑死锁。
模块 3：极致实时体验的异步架构 (Zero-Perceived-Latency Design)
解决引入 Tool Calling 后必然带来的物理延迟问题，展示对用户体验（UX）的极致工程把控。

技术选型：Semantic Routing (语义路由) + Async Streaming (异步流式反馈) + Optimistic Prefetching (乐观预加载)
设计痛点：复杂的 Agent 链路和查库操作会引入 1~3 秒的物理延迟，在纯语音交互中会造成严重的“死寂”体验。
工程落地：快慢轨分流：建立意图分类器。基础指令走“快轨”（直接与多模态大模型进行实时音频交互）；复杂问题（需查库、改计划）走“慢轨”（唤醒后台 Agent）。
异步过渡语：当请求进入慢轨时，系统在 500ms 内触发一句预设音频（如“好的，我帮您查一下补救方案…”），掩盖后台 Agent 查库的真实耗时。
状态预加载：利用 LangGraph 预测用户下一步可能遇到的问题，提前将相关烹饪知识注入当前大模型的上下文缓存中，将部分未来的“慢轨”请求转化为“快轨”。
模块 4：外挂知识库与检索增强 (RAG & Vector Database)
将通用大模型转化为具备专业领域知识的垂直系统，消除幻觉。

技术选型：Milvus Lite / Qdrant (轻量级向量数据库) + Text Embeddings
设计痛点：大模型内置的烹饪知识可能不准确，或者在面对具体的“下厨房”高评分菜谱时发生幻觉，给出错误的火候或配比指导。
工程落地：将专业的烹饪指南和特定菜谱的常见问答切片并向量化存入数据库。当用户询问“没有罗勒叶怎么办”时，Agent 通过工具调用检索向量数据库，提取真实的替代方案再生成语音反馈，确保食品安全与操作的绝对准确性。
模块 5：工业级可观测性与评测体系 (Observability & LLM-as-a-Judge)
展示系统维护与迭代的专业素养，这是高级开发岗位的核心加分项。

技术选型：LangSmith / Phoenix + 自定义 Eval 脚本
设计痛点：在黑盒的大模型交互中，无法定位高延迟节点，也无法量化修改 Prompt 后系统容错率的提升。
工程落地：链路追踪 (Tracing)：将每一次 LangGraph 状态机跳转、工具调用的输入输出、耗时，以及 RAG 的命中率全部打点记录。
离线评测 (Evaluation)：构建包含 100 种厨房突发状况（如口齿不清、背景巨响、错误操作）的测试集。使用一个独立的、能力更强的离线 LLM (如 GPT-4o 或 Gemini 1.5 Pro) 作为裁判，批量跑测系统的处理准确率，形成可量化的迭代指标。