import { useCallback, useEffect, useRef, useState, type RefObject } from 'react'
import { browserSocketUrl, parseServerMessage, type ClientMessage, type Viewport } from './protocol'

export type BrowserStatus = 'connecting' | 'loading' | 'live' | 'busy' | 'idle' | 'disconnected' | 'error'

export type BrowserPage = { url: string; title: string; appId: number | null }

export type BrowserNotice = { kind: 'blocked' | 'popup'; url: string }

const NOTICE_MS = 10_000

/** Подключение к серверу окна игры: кадры рисуются в canvas, ввод уходит обратно. */
export function useGameBrowser(appId: number, canvasRef: RefObject<HTMLCanvasElement | null>) {
  const [status, setStatus] = useState<BrowserStatus>('connecting')
  const [page, setPage] = useState<BrowserPage | null>(null)
  const [notice, setNotice] = useState<BrowserNotice | null>(null)
  const [attempt, setAttempt] = useState(0)
  const socketRef = useRef<WebSocket | null>(null)
  const viewportRef = useRef<Viewport>({ width: 1280, height: 720 })
  const wantedSizeRef = useRef<Viewport | null>(null)
  const appIdRef = useRef(appId)

  const send = useCallback((message: ClientMessage) => {
    const socket = socketRef.current
    if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify(message))
  }, [])

  useEffect(() => {
    const socket = new WebSocket(browserSocketUrl(window.location, import.meta.env.VITE_GAME_BROWSER_WS))
    socket.binaryType = 'blob'
    socketRef.current = socket
    let received = 0
    let drawn = 0
    let live = false
    let finished = false // сервер сам закрыл окно (простой, занято) — не показываем «связь потеряна»

    const draw = async (frame: Blob, number: number) => {
      const bitmap = await createImageBitmap(frame)
      const canvas = canvasRef.current
      if (number < drawn || !canvas) return bitmap.close() // пришёл кадр новее — этот уже не нужен
      drawn = number
      if (canvas.width !== bitmap.width || canvas.height !== bitmap.height) {
        canvas.width = bitmap.width
        canvas.height = bitmap.height
      }
      canvas.getContext('2d')?.drawImage(bitmap, 0, 0)
      bitmap.close()
      if (!live) {
        live = true
        setStatus('live')
      }
    }

    socket.onopen = () => {
      const size = wantedSizeRef.current
      if (size) socket.send(JSON.stringify({ type: 'resize', ...size }))
      socket.send(JSON.stringify({ type: 'open', app_id: appIdRef.current }))
    }

    socket.onmessage = (event: MessageEvent<Blob | string>) => {
      if (typeof event.data !== 'string') {
        draw(event.data, ++received).catch(() => undefined)
        return
      }
      const message = parseServerMessage(event.data)
      if (!message) return
      switch (message.type) {
        case 'ready':
          viewportRef.current = message.viewport
          if (!live) setStatus('loading')
          break
        case 'state':
          viewportRef.current = message.viewport
          setPage({ url: message.url, title: message.title, appId: message.app_id })
          break
        case 'blocked':
        case 'popup':
          setNotice({ kind: message.type, url: message.url })
          break
        case 'closed':
          finished = true
          setStatus('idle')
          break
        case 'error':
          if (message.code === 'bad_message') break
          finished = true
          setStatus(message.code === 'busy' ? 'busy' : 'error')
          break
      }
    }

    socket.onclose = () => {
      if (!finished) setStatus('disconnected')
    }

    return () => {
      socket.onclose = null
      socket.close()
      socketRef.current = null
    }
  }, [attempt, canvasRef])

  // Другая игра — в том же окне, без переподключения.
  useEffect(() => {
    appIdRef.current = appId
    send({ type: 'open', app_id: appId })
  }, [appId, send])

  useEffect(() => {
    if (!notice) return
    const timer = window.setTimeout(() => setNotice(null), NOTICE_MS)
    return () => window.clearTimeout(timer)
  }, [notice])

  const resize = useCallback(
    (size: Viewport) => {
      wantedSizeRef.current = size
      send({ type: 'resize', ...size })
    },
    [send],
  )

  const reconnect = useCallback(() => {
    setStatus('connecting')
    setAttempt((n) => n + 1)
  }, [])

  return {
    status,
    page,
    notice,
    dismissNotice: useCallback(() => setNotice(null), []),
    send,
    resize,
    reconnect,
    viewport: viewportRef,
  }
}
