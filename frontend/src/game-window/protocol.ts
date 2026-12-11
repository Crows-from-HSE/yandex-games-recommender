// Протокол окна игры (docs/game-window.md): страница ↔ сервер game_browser по WebSocket.
// Бинарные сообщения сервера — кадры JPEG, текстовые — JSON ниже.

export type Viewport = { width: number; height: number }

export type ServerMessage =
  | { type: 'ready'; viewport: Viewport; idle_seconds: number }
  | { type: 'state'; url: string; app_id: number | null; title: string; viewport: Viewport }
  | { type: 'blocked'; url: string }
  | { type: 'popup'; url: string }
  | { type: 'closed'; reason: string }
  | { type: 'error'; code: string; message: string }

export type MouseButton = 'left' | 'middle' | 'right'

export type ClientMessage =
  | { type: 'open'; app_id: number }
  | { type: 'resize'; width: number; height: number }
  | { type: 'mouse'; action: 'move' | 'down' | 'up'; x: number; y: number; button: MouseButton }
  | { type: 'wheel'; x: number; y: number; dx: number; dy: number }
  | { type: 'key'; action: 'down' | 'up'; code: string }
  | { type: 'nav'; action: 'back' | 'reload' }

type Rect = { left: number; top: number; width: number; height: number }

const SERVER_TYPES = new Set(['ready', 'state', 'blocked', 'popup', 'closed', 'error'])
const KEY_CODE = /^[A-Za-z0-9]{1,24}$/
const LINE_PX = 16

export const yandexGameUrl = (appId: number) => `https://yandex.ru/games/app/${appId}`

/** Адрес WebSocket: свой из VITE_GAME_BROWSER_WS или /browser/ws на том же хосте. */
export function browserSocketUrl(location: { protocol: string; host: string }, override?: string): string {
  if (override) return override
  const scheme = location.protocol === 'https:' ? 'wss' : 'ws'
  return `${scheme}://${location.host}/browser/ws`
}

export function parseServerMessage(data: string): ServerMessage | null {
  try {
    const message: unknown = JSON.parse(data)
    if (typeof message === 'object' && message !== null && SERVER_TYPES.has((message as { type?: string }).type ?? '')) {
      return message as ServerMessage
    }
  } catch {
    // не JSON — пропускаем
  }
  return null
}

/** Точка на canvas → координаты в окне Chromium (canvas растянут на свой блок). */
export function toViewport(clientX: number, clientY: number, rect: Rect, viewport: Viewport) {
  const x = ((clientX - rect.left) / Math.max(rect.width, 1)) * viewport.width
  const y = ((clientY - rect.top) / Math.max(rect.height, 1)) * viewport.height
  return {
    x: Math.round(Math.min(Math.max(x, 0), viewport.width - 1)),
    y: Math.round(Math.min(Math.max(y, 0), viewport.height - 1)),
  }
}

export function mouseButton(button: number): MouseButton | null {
  return button === 0 ? 'left' : button === 1 ? 'middle' : button === 2 ? 'right' : null
}

/** Клавиши с Cmd остаются у браузера игрока (копировать, закрыть вкладку…), остальные — в игру. */
export function shouldForwardKey(event: { code: string; metaKey: boolean }): boolean {
  return !event.metaKey && KEY_CODE.test(event.code)
}

/** deltaMode колеса (пиксели, строки, страницы) → пиксели. */
export function wheelPixels(delta: number, deltaMode: number, pageSize: number): number {
  if (deltaMode === 1) return delta * LINE_PX
  if (deltaMode === 2) return delta * pageSize
  return delta
}
