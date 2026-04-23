# Frontend — 烹饪语音助手

**Vite + React** 客户端：通过 **FastRTC** 与后端建立 WebRTC 音频通道；使用 **Silero VAD**（`@ricky0123/vad-web`）在浏览器侧门控上行，降低静音与噪声上传。

## 环境

- **Node.js** 建议 20+
- 包管理：npm（见 `package-lock.json` 若存在）

```bash
cd frontend
npm install
```

## 环境变量

Vite 仅暴露以 `VITE_` 开头的变量。复制示例并按需修改：

```bash
cp .env.example .env.local
```

| 变量 | 说明 |
|------|------|
| `VITE_API_BASE` | 后端 FastAPI 根地址（无尾斜杠），用于 FastRTC 信令与 API。默认 `http://127.0.0.1:8000`。 |

代码回退：若未设置，使用 `http://127.0.0.1:8000`（见 `src/App.tsx`）。

**注意：** 勿在前端存放 Gemini 或任何服务端密钥。

## 开发

```bash
npm run dev
```

默认开发端口 **5173**；后端需已配置 CORS 允许 `http://127.0.0.1:5173` 与 `http://localhost:5173`。

## 构建与预览

```bash
npm run build
npm run preview
```

## 代码结构（概要）

| 区域 | 说明 |
|------|------|
| `src/voice/` | 麦克风门控、波形、上行状态条、语音控制台 UI |
| `src/webrtc/` | FastRTC 客户端封装 |
| `src/App.tsx` | 应用壳与 `VITE_API_BASE` |

## 相关文档

- [../README.md](../README.md) — 仓库总览与联调步骤  
- [../docs/ARCHITECTURE.md](../docs/ARCHITECTURE.md) — 前端在整体架构中的角色  
