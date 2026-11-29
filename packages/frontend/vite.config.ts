import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { fileURLToPath } from 'node:url'

// https://vite.dev/config/
export default defineConfig({
  // Share the repository's configuration; only VITE_* values reach the client.
  envDir: fileURLToPath(new URL('../../', import.meta.url)),
  plugins: [react()],
})
