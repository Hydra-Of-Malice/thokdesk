import react from '@vitejs/plugin-react'
import { defineConfig, loadEnv } from 'vite'

// In development every backend path is proxied to the FastAPI server, so the browser
// talks to one origin and no CORS setup is needed. Point VITE_PROXY_TARGET elsewhere
// to develop against a deployed backend.
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  const target = env.VITE_PROXY_TARGET || 'http://localhost:8000'
  const backend = { target, changeOrigin: true }
  return {
    plugins: [react()],
    server: {
      port: 5173,
      proxy: {
        '/api': backend,
        '/chat/': backend,
        '/orders/': backend,
        '/health': backend,
        '/ops': backend,
        '/privacy': backend,
        '/data-deletion': backend,
      },
    },
  }
})
