import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// The built files are committed in static/admin, so the server needs no Node.js.
export default defineConfig({
  plugins: [react()],
  base: '/static/admin/',
  build: { outDir: '../static/admin', emptyOutDir: true },
  server: { proxy: { '/admin/api': 'http://127.0.0.1:8000' } },
})
