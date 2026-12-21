import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, '.', 'GEOGUARD_')
  const target = env.GEOGUARD_BACKEND_URL || 'http://127.0.0.1:8000'
  const proxy = { '/api': target, '/evaluate': target }

  return { plugins: [react()], server: { proxy }, preview: { proxy } }
})
