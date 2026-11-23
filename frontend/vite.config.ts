import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// Dev server proxies the API to `va api` (127.0.0.1:8077; `VA_API_PROXY` — another one, e.g. a
// branch's API next to the main one).
export default defineConfig({
  plugins: [react()],
  server: {
    host: '127.0.0.1',
    proxy: { '/api': process.env.VA_API_PROXY ?? 'http://127.0.0.1:8077' },
    // A stand runs next to an IDE that may have used up the inotify limit: polling keeps HMR and
    // the file watcher working (`VA_API_PROXY` is set by a stand; `VITE_USE_POLLING` forces it).
    watch:
      process.env.VITE_USE_POLLING === '1' || process.env.VA_API_PROXY
        ? { usePolling: true }
        : undefined,
  },
})
