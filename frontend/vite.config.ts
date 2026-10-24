import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// Dev server proxies the API to `va api` (127.0.0.1:8077).
export default defineConfig({
  plugins: [react()],
  server: {
    host: '127.0.0.1',
    proxy: { '/api': 'http://127.0.0.1:8077' },
  },
})
