# Backend — 烹饪语音助手

FastAPI 应用：`/voice` 挂载 **FastRTC** 流，由 `GeminiLivePassthroughHandler` 将上行 PCM 桥接到 **Gemini Multimodal Live**，下行音频回传浏览器；可选开启 **LangGraph** 烹饪状态机、`POST /api/cooking/*` 调试 API。

## 环境

- Python **3.11+**（`requirements.txt` 与注释一致）
- 依赖：`pip install -r requirements.txt`

从仓库根目录：

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# 编辑 .env — 至少配置 GEMINI_API_KEY 或 GOOGLE_API_KEY
```

环境变量完整列表与说明见 **[.env.example](.env.example)**。

## 运行

推荐使用项目虚拟环境内的 uvicorn（避免全局 Python 版本不一致）：

```bash
cd backend
source .venv/bin/activate
uvicorn main:app --host 127.0.0.1 --port 8000
```

- `GET /health` — 存活探针  
- WebRTC / FastRTC — `POST` 等与 `/voice` 前缀配合（由前端 FastRTC 客户端调用）

应用在启动时会 `load_dotenv(backend/.env)`。

## 测试

```bash
cd backend
source .venv/bin/activate
pytest
```

## LangGraph Studio（可选）

本地调试编译后的图（与 `cooking_agent` 同源）：

```bash
pip install 'langgraph-cli[inmem]'
cd backend
langgraph dev
```

配置入口：`langgraph.json`（图 id `cooking` → `cooking_agent/studio_graph.py`）。

## 主要目录

| 路径 | 说明 |
|------|------|
| `main.py` | FastAPI 入口、CORS、`/voice`、烹饪 REST API |
| `gemini_live_handler.py` | Live 会话、转写、与 LangGraph / Tool Router 衔接 |
| `cooking_agent/` | 图、工具、会话存储、RAG、意图分类、持久化等 |
| `recipes/` | 示例菜谱 JSON |
| `data/` | 默认知识片段、用户进度、Live 日志等数据目录 |
| `tests/` | pytest |

## 相关文档

- [../docs/ARCHITECTURE.md](../docs/ARCHITECTURE.md)  
- [../docs/DEVELOPMENT_PLAN.md](../docs/DEVELOPMENT_PLAN.md)  
