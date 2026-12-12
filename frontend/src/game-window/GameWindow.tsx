import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from 'react'
import { ArrowLeftIcon, CloseIcon, ExternalLinkIcon, ReloadIcon } from '../ui/Icons'
import { mouseButton, shouldForwardKey, toViewport, wheelPixels, yandexGameUrl, type MouseButton } from './protocol'
import { useGameBrowser, type BrowserStatus } from './useGameBrowser'
import './GameWindow.css'

export type PlayRating = { app_id: number; liked: boolean; played_seconds: number }

type Props = {
  appId: number
  title?: string
  onRate?: (rating: PlayRating) => void
  onClose?: () => void
  /** Игрок ушёл играть на Яндекс Игры по ссылке — для журнала переходов. */
  onExternal?: () => void
}

const RESIZE_DEBOUNCE_MS = 200

const OVERLAY: Partial<Record<BrowserStatus, { text: string; action?: 'reconnect' }>> = {
  connecting: { text: 'Подключаемся к окну игры…' },
  loading: { text: 'Открываем игру на Яндекс Играх…' },
  busy: { text: 'Все окна игр сейчас заняты. Попробуйте через минуту или откройте игру на Яндекс Играх.', action: 'reconnect' },
  idle: { text: 'Окно закрылось: долго не было действий.', action: 'reconnect' },
  disconnected: { text: 'Связь с окном игры потеряна.', action: 'reconnect' },
  error: { text: 'Окно игры не запустилось.', action: 'reconnect' },
}

/**
 * Окно Яндекс Игр внутри стенда: настоящая страница игры открыта в Chromium на сервере,
 * сюда приходит картинка, а мышь и клавиатура уходят обратно. Оценка — наша логика поверх.
 */
export function GameWindow({ appId, title, onRate, onClose, onExternal }: Props) {
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const stageRef = useRef<HTMLDivElement>(null)
  const browser = useGameBrowser(appId, canvasRef)
  const { send, resize } = browser
  const pressedKeys = useRef(new Set<string>())
  const pressedButtons = useRef(new Set<MouseButton>())
  const pendingMove = useRef<{ x: number; y: number } | null>(null)
  const moveFrame = useRef(0)

  // Оценка — всегда для игры с карточки (appId), даже если игрок ушёл в другую прямо на Яндексе:
  // результат пишется только для показанных в сессии игр.
  const openedAt = useRef(0)
  const [rated, setRated] = useState<Record<number, boolean>>({})
  const wandered = browser.page?.appId != null && browser.page.appId !== appId

  useEffect(() => {
    openedAt.current = Date.now()
  }, [appId])

  const point = (clientX: number, clientY: number) => {
    const canvas = canvasRef.current
    if (!canvas) return { x: 0, y: 0 }
    const viewport = canvas.width > 0 ? { width: canvas.width, height: canvas.height } : browser.viewport.current
    return toViewport(clientX, clientY, canvas.getBoundingClientRect(), viewport)
  }

  // Размер окна Chromium = размер блока на странице, чтобы картинка шла 1:1.
  useEffect(() => {
    const stage = stageRef.current
    if (!stage) return
    let timer = 0
    const observer = new ResizeObserver(([entry]) => {
      window.clearTimeout(timer)
      timer = window.setTimeout(() => {
        const { width, height } = entry.contentRect
        resize({ width: Math.round(width), height: Math.round(height) })
      }, RESIZE_DEBOUNCE_MS)
    })
    observer.observe(stage)
    return () => {
      observer.disconnect()
      window.clearTimeout(timer)
    }
  }, [resize])

  // Колесо — через addEventListener: React вешает его пассивным, и страница стенда прокручивалась бы.
  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas) return
    const onWheel = (event: WheelEvent) => {
      event.preventDefault()
      const rect = canvas.getBoundingClientRect()
      const viewport = { width: canvas.width || 1, height: canvas.height || 1 }
      const { x, y } = toViewport(event.clientX, event.clientY, rect, viewport)
      send({
        type: 'wheel',
        x,
        y,
        dx: wheelPixels(event.deltaX, event.deltaMode, viewport.width),
        dy: wheelPixels(event.deltaY, event.deltaMode, viewport.height),
      })
    }
    canvas.addEventListener('wheel', onWheel, { passive: false })
    return () => canvas.removeEventListener('wheel', onWheel)
  }, [send])

  useEffect(() => () => cancelAnimationFrame(moveFrame.current), [])

  const onPointerDown = (event: PointerEvent<HTMLCanvasElement>) => {
    const button = mouseButton(event.button)
    if (!button) return
    event.preventDefault()
    event.currentTarget.focus()
    event.currentTarget.setPointerCapture(event.pointerId)
    pressedButtons.current.add(button)
    send({ type: 'mouse', action: 'down', button, ...point(event.clientX, event.clientY) })
  }

  const onPointerUp = (event: PointerEvent<HTMLCanvasElement>) => {
    const button = mouseButton(event.button)
    if (!button || !pressedButtons.current.delete(button)) return
    send({ type: 'mouse', action: 'up', button, ...point(event.clientX, event.clientY) })
  }

  // Движения мыши — не чаще кадра анимации.
  const onPointerMove = (event: PointerEvent<HTMLCanvasElement>) => {
    pendingMove.current = point(event.clientX, event.clientY)
    if (moveFrame.current) return
    moveFrame.current = requestAnimationFrame(() => {
      moveFrame.current = 0
      const target = pendingMove.current
      if (target) send({ type: 'mouse', action: 'move', button: 'left', ...target })
    })
  }

  const onKeyDown = (event: KeyboardEvent<HTMLCanvasElement>) => {
    if (!shouldForwardKey(event)) return
    event.preventDefault() // пробел и стрелки не прокручивают стенд
    if (event.repeat) return
    pressedKeys.current.add(event.code)
    send({ type: 'key', action: 'down', code: event.code })
  }

  const onKeyUp = (event: KeyboardEvent<HTMLCanvasElement>) => {
    if (!pressedKeys.current.delete(event.code)) return
    event.preventDefault()
    send({ type: 'key', action: 'up', code: event.code })
  }

  // Ушли из окна — отпускаем всё, иначе в игре «залипнет» клавиша.
  const onBlur = () => {
    for (const code of pressedKeys.current) send({ type: 'key', action: 'up', code })
    pressedKeys.current.clear()
  }

  const rate = (liked: boolean) => {
    setRated((r) => ({ ...r, [appId]: liked }))
    onRate?.({ app_id: appId, liked, played_seconds: Math.round((Date.now() - openedAt.current) / 1000) })
  }

  const overlay = OVERLAY[browser.status]
  const pageTitle = browser.page?.title ? cleanTitle(browser.page.title) : ''
  const shownTitle = wandered ? pageTitle : title || pageTitle
  const rating = rated[appId]

  return (
    <section className="game-window">
      <header className="game-window__bar">
        {onClose && (
          <button type="button" className="game-window__close" onClick={onClose}>
            <ArrowLeftIcon size={15} />
            <span>К карточке</span>
          </button>
        )}
        <button type="button" onClick={() => send({ type: 'nav', action: 'back' })} title="Назад" aria-label="Назад">
          <ArrowLeftIcon size={16} />
        </button>
        <button type="button" onClick={() => send({ type: 'nav', action: 'reload' })} title="Обновить" aria-label="Обновить">
          <ReloadIcon size={16} />
        </button>
        <span className="game-window__title">{shownTitle || 'Яндекс Игры'}</span>
        <a className="game-window__external" href={yandexGameUrl(appId)} target="_blank" rel="noopener noreferrer" onClick={onExternal}>
          <span>Открыть на Яндекс Играх</span>
          <ExternalLinkIcon size={14} />
        </a>
      </header>

      <div className="game-window__stage" ref={stageRef}>
        <canvas
          ref={canvasRef}
          className="game-window__canvas"
          tabIndex={0}
          aria-label={`Игра «${shownTitle || appId}»`}
          onPointerDown={onPointerDown}
          onPointerUp={onPointerUp}
          onPointerCancel={onPointerUp}
          onPointerMove={onPointerMove}
          onKeyDown={onKeyDown}
          onKeyUp={onKeyUp}
          onBlur={onBlur}
          onContextMenu={(event) => event.preventDefault()}
        />
        {overlay && (
          <div className="game-window__overlay" role="status">
            <p>{overlay.text}</p>
            {overlay.action && (
              <div className="game-window__overlay-actions">
                <button type="button" onClick={browser.reconnect}>
                  Открыть окно снова
                </button>
                <a href={yandexGameUrl(appId)} target="_blank" rel="noopener noreferrer" onClick={onExternal}>
                  Играть на Яндекс Играх ↗
                </a>
              </div>
            )}
          </div>
        )}
        {browser.notice && (
          <div className="game-window__notice" role="alert">
            <span>
              {browser.notice.kind === 'blocked' ? 'Ссылка ведёт за пределы Яндекс Игр.' : 'Игра хочет открыть новое окно.'}
            </span>
            <a href={browser.notice.url} target="_blank" rel="noopener noreferrer" onClick={browser.dismissNotice}>
              Открыть у себя ↗
            </a>
            <button type="button" onClick={browser.dismissNotice} aria-label="Скрыть">
              <CloseIcon size={14} />
            </button>
          </div>
        )}
      </div>

      <footer className="game-window__rate">
        {rating === undefined ? (
          <>
            <span>{wandered && title ? `Понравилась «${title}»?` : 'Понравилась игра?'}</span>
            <button type="button" className="game-window__no" onClick={() => rate(false)}>
              Нет
            </button>
            <button type="button" className="game-window__yes" onClick={() => rate(true)}>
              Да
            </button>
          </>
        ) : (
          <>
            <span>{rating ? 'Записали: понравилась' : 'Записали: не понравилась'}</span>
            <button type="button" className="game-window__change" onClick={() => rate(!rating)}>
              Изменить
            </button>
          </>
        )}
      </footer>
    </section>
  )
}

/** «Red Ball 4 - играть онлайн бесплатно на сервисе Яндекс Игры» → «Red Ball 4». */
function cleanTitle(title: string): string {
  return title.replace(/\s+-\s+играть онлайн.*$/i, '').trim()
}
