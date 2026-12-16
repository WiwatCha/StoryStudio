import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

const api = 'http://localhost:8765'
export default defineConfig({
  plugins: [react()],
  server: { proxy: { '/api': api, '/files': api, '/ws': { target: api, ws: true } } },
})
