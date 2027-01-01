import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

export default defineConfig(({ mode }) => ({
  base: './', // the demo is served from a sub-folder on GitHub Pages
  publicDir: mode === 'demo' && 'demo', // the recordings, see src/api/export.py
  plugins: [react(), tailwindcss()],
  server: { proxy: { '/api': 'http://127.0.0.1:8000' } },
}))
