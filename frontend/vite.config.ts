import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    // 明确监听 IPv4，避免仅 [::1] 时浏览器用 127.0.0.1 无法打开
    host: '127.0.0.1',
    port: 5173,
    strictPort: true,
  },
})
