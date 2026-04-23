# 烹饪语音助手（Cooking Assistant）

端到端语音烹饪助手：**浏览器 WebRTC + FastRTC + FastAPI**，语音经 **Gemini Multimodal Live** 实时理解与回复；Phase 2 起在服务端用 **LangGraph** 维护菜谱状态、工具调用与可选 RAG。

## 技术栈一览

| 部分 | 技术 |
|------|------|
| 前端 | React 19、Vite 8、FastRTC 客户端、Silero VAD（`@ricky0123/vad-web`） |
| 后端 | Python 3.11+、FastAPI、FastRTC、`google-genai`、LangGraph、LangChain Core |
| 实时语音 | Gemini Multimodal Live（原生音频进出） |

## 快速开始

### 前置条件

- **Node.js**（建议 20+）与 **npm**
- **Python 3.11+**
- **Google AI Studio / Gemini API Key**（写入后端 `.env`，勿提交仓库）

### 1. 后端

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
# 编辑 .env，至少填写 GEMINI_API_KEY（或 GOOGLE_API_KEY）
.venv/bin/uvicorn main:app --host 127.0.0.1 --port 8000
```

健康检查：<http://127.0.0.1:8000/health>  
语音 WebRTC 挂载路径：`/voice`（由 FastRTC 提供）。

### 2. 前端

```bash
cd frontend
npm install
cp .env.example .env.local   # 可选；默认已指向本机 8000 端口
npm run dev
```

开发服务器通常为 <http://127.0.0.1:5173>。后端 CORS 已允许 `localhost:5173` 与 `127.0.0.1:5173`。

### 3. 联调

1. 先启动后端，再启动前端。  
2. 在页面中连接麦克风，确认能与模型进行低延迟语音对话。  
3. 烹饪相关逻辑由环境变量控制，详见 `backend/.env.example`。

## 仓库结构

```
Cooking_Assistant/
├── backend/          # FastAPI、Gemini Live、LangGraph、cooking_agent
├── frontend/         # Vite + React 语音控制台
├── docs/             # 架构与开发计划（团队必读）
└── README.md         # 本文件
```

## 文档

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — 分层架构、快慢轨、RAG、LangSmith、目录说明  
- [docs/DEVELOPMENT_PLAN.md](docs/DEVELOPMENT_PLAN.md) — 阶段目标、已实现能力、环境变量与 API 索引  
- [backend/README.md](backend/README.md) — 后端命令、测试、Studio  
- [frontend/README.md](frontend/README.md) — 前端构建与环境变量  

## 测试

```bash
cd backend
source .venv/bin/activate
pytest
```

部分集成测试可能需要有效的 API Key，以各测试文件说明为准。

## 安全提示

- **不要**将 `.env`、API Key 或 LangSmith 密钥提交到 Git。  
- 仅使用 `*.example` 文件作为模板；队友各自维护本地 `backend/.env` 与 `frontend/.env.local`。

## 许可

若对外发布代码，请在仓库根目录补充 `LICENSE` 并由负责人选定协议。
