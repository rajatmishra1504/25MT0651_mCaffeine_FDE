import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// During development the Vue app runs on http://localhost:5173 and Flask on :5000.
// The proxy forwards API calls to Flask, so the browser sees one origin (no CORS needed).
// In production Flask serves the built files from frontend/dist, so it's one origin there too.
export default defineConfig({
  plugins: [vue()],
  server: {
    proxy: {
      '/api': 'http://127.0.0.1:5000',
      '/health': 'http://127.0.0.1:5000',
      '/files': 'http://127.0.0.1:5000',
    },
  },
})
