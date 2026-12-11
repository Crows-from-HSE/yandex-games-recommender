/// <reference types="vitest/config" />
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// Сервер окна игры (uvicorn game_browser.server:app). На стенде /browser отдаёт тот же адрес.
const gameBrowser = process.env.GAME_BROWSER_URL ?? 'http://127.0.0.1:8090'
const proxy = { '/browser': { target: gameBrowser, ws: true } }

export default defineConfig({
  plugins: [react()],
  server: { proxy },
  preview: { proxy },
  test: { environment: 'node' },
})
