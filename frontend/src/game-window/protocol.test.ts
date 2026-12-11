import { describe, expect, it } from 'vitest'
import {
  browserSocketUrl,
  mouseButton,
  parseServerMessage,
  shouldForwardKey,
  toViewport,
  wheelPixels,
  yandexGameUrl,
} from './protocol'

describe('toViewport', () => {
  const rect = { left: 100, top: 50, width: 640, height: 360 }
  const viewport = { width: 1280, height: 720 }

  it('масштабирует точку с canvas в окно Chromium', () => {
    expect(toViewport(420, 230, rect, viewport)).toEqual({ x: 640, y: 360 })
  })

  it('прижимает точки за краем canvas к окну', () => {
    expect(toViewport(0, 0, rect, viewport)).toEqual({ x: 0, y: 0 })
    expect(toViewport(5000, 5000, rect, viewport)).toEqual({ x: 1279, y: 719 })
  })
})

describe('ввод', () => {
  it('кнопки мыши', () => {
    expect(mouseButton(0)).toBe('left')
    expect(mouseButton(1)).toBe('middle')
    expect(mouseButton(2)).toBe('right')
    expect(mouseButton(3)).toBeNull()
  })

  it('клавиши с Cmd не уходят в игру', () => {
    expect(shouldForwardKey({ code: 'KeyW', metaKey: false })).toBe(true)
    expect(shouldForwardKey({ code: 'ArrowLeft', metaKey: false })).toBe(true)
    expect(shouldForwardKey({ code: 'KeyR', metaKey: true })).toBe(false)
    expect(shouldForwardKey({ code: '', metaKey: false })).toBe(false)
  })

  it('колесо в строках и страницах переводится в пиксели', () => {
    expect(wheelPixels(3, 0, 720)).toBe(3)
    expect(wheelPixels(3, 1, 720)).toBe(48)
    expect(wheelPixels(1, 2, 720)).toBe(720)
  })
})

describe('адреса и сообщения', () => {
  it('WebSocket на том же хосте, wss для https', () => {
    expect(browserSocketUrl({ protocol: 'http:', host: 'localhost:5173' })).toBe('ws://localhost:5173/browser/ws')
    expect(browserSocketUrl({ protocol: 'https:', host: 'stand.example' })).toBe('wss://stand.example/browser/ws')
    expect(browserSocketUrl({ protocol: 'https:', host: 'x' }, 'ws://127.0.0.1:8090/browser/ws')).toBe(
      'ws://127.0.0.1:8090/browser/ws',
    )
  })

  it('ссылка на игру', () => {
    expect(yandexGameUrl(272081)).toBe('https://yandex.ru/games/app/272081')
  })

  it('разбирает только известные сообщения', () => {
    expect(parseServerMessage('{"type":"blocked","url":"https://example.com/"}')).toEqual({
      type: 'blocked',
      url: 'https://example.com/',
    })
    expect(parseServerMessage('{"type":"nope"}')).toBeNull()
    expect(parseServerMessage('не json')).toBeNull()
  })
})
