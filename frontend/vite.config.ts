import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// Dev server proxies the API to `va api` (127.0.0.1:8077; `VA_API_PROXY` — another one, e.g. a
// branch's API next to the main one).
export default defineConfig({
  plugins: [react()],
  server: {
    host: '127.0.0.1',
    proxy: { '/api': process.env.VA_API_PROXY ?? 'http://127.0.0.1:8077' },
  },
})
