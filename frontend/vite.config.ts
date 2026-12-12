/// <reference types="vitest/config" />
import https from 'node:https'
import os from 'node:os'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// Бэкенд стенда (#36) и сервер окна игры. На стенде всё на одном адресе, здесь — прокси.
const backend = process.env.BACKEND_URL ?? 'http://127.0.0.1:8000'
const gameBrowser = process.env.GAME_BROWSER_URL ?? 'http://127.0.0.1:8090'

// С VPN в режиме TUN обложки с avatars.mds.yandex.net не грузятся. DIRECT_INTERFACE=en0 — dev-сервер
// забирает их сам через этот интерфейс, мимо VPN (как BROWSER_DIRECT_INTERFACE у окна игры).
const directInterface = process.env.DIRECT_INTERFACE
const localAddress = directInterface
  ? os.networkInterfaces()[directInterface]?.find((a) => a.family === 'IPv4')?.address
  : undefined
if (directInterface && !localAddress) throw new Error(`DIRECT_INTERFACE=${directInterface}: у интерфейса нет IPv4-адреса`)

const proxy = {
  '/api': { target: backend },
  '/health': { target: backend },
  '/browser': { target: gameBrowser, ws: true },
  '/covers': {
    target: 'https://avatars.mds.yandex.net',
    changeOrigin: true,
    rewrite: (path: string) => path.replace(/^\/covers/, ''),
    agent: localAddress ? new https.Agent({ localAddress, keepAlive: true }) : undefined,
  },
}

export default defineConfig({
  plugins: [react()],
  server: { proxy },
  preview: { proxy },
  test: {
    environment: 'happy-dom',
    setupFiles: ['./src/tests/testSetup.ts'],
  },
})
