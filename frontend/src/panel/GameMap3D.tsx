import { useEffect, useMemo, useRef, useState, type PointerEvent } from 'react'
import type { GameMap, Genre, Profile } from '../api/types'
import { OTHER_COLOR, ease, frame3, genreColors, perspective, rotate, toUnit, type Vec3 } from './mapMath'
import './GameMap3D.css'

type Props = { map: GameMap; profile: Profile | null; genres: Genre[] }

const HEIGHT = 300
const MOVE_MS = 700
const AUTO_SPEED = 0.12 // радиан в секунду
const RESUME_AFTER_MS = 2500 // после перетаскивания автоповорот возвращается не сразу
const START: { yaw: number; pitch: number } = { yaw: 0.6, pitch: 0.35 }
const FPS = 30

type Marker = { p: Vec3; color: string; r: number; halo?: boolean }

/**
 * 3D-карта игр (#57): все точки из GET /api/map в трёх главных компонентах, поверх — понравившиеся,
 * непонравившиеся и точка профиля, которая плавно переезжает после ответа. Поворот — мышью или пальцем.
 */
export function GameMap3D({ map, profile, genres }: Props) {
  const wrapRef = useRef<HTMLDivElement>(null)
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const [width, setWidth] = useState(0)
  const [spinning, setSpinning] = useState(() => !window.matchMedia('(prefers-reduced-motion: reduce)').matches)
  const view = useRef({ ...START })
  const drag = useRef<{ x: number; y: number; id: number } | null>(null)
  const pausedUntil = useRef(0)
  const shown = useRef<Vec3 | null>(null) // где точка профиля нарисована сейчас (для анимации)
  const target = useRef<{ from: Vec3 | null; to: Vec3 | null; started: number }>({ from: null, to: null, started: 0 })
  const redraw = useRef<() => void>(() => undefined)

  const box = useMemo(() => frame3(map.points), [map])
  const colors = useMemo(() => genreColors(map.points), [map])
  const titles = useMemo(() => new Map(genres.map((g) => [g.name, g.title])), [genres])
  const flat = useMemo(() => map.points.every((p) => p.z == null), [map])

  // Точки в единичном кубе, сгруппированные по цвету: один fillStyle на группу — быстро даже на 20 тыс.
  const groups = useMemo(() => {
    const byColor = new Map<string, number[]>()
    for (const p of map.points) {
      const color = colors.get(p.genre ?? '') ?? OTHER_COLOR
      const list = byColor.get(color) ?? []
      list.push(...toUnit(p, box))
      byColor.set(color, list)
    }
    return [...byColor.entries()].map(([color, xyz]) => ({ color, xyz: Float32Array.from(xyz) }))
  }, [map, box, colors])

  useEffect(() => {
    const wrap = wrapRef.current
    if (!wrap) return
    const observer = new ResizeObserver(([entry]) => setWidth(Math.round(entry.contentRect.width)))
    observer.observe(wrap)
    return () => observer.disconnect()
  }, [])

  // Новая точка профиля — анимация переезда от того места, где она нарисована сейчас.
  useEffect(() => {
    const raw = profile?.map.profile
    const to = raw?.x != null && raw.y != null ? toUnit({ x: raw.x, y: raw.y, z: raw.z }, box) : null
    target.current = { from: shown.current ?? to, to, started: performance.now() }
    redraw.current()
  }, [profile, box])

  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas || !width) return
    const dpr = window.devicePixelRatio || 1
    canvas.width = Math.round(width * dpr)
    canvas.height = Math.round(HEIGHT * dpr)
    canvas.style.width = `${width}px`
    canvas.style.height = `${HEIGHT}px`
    const ctx = canvas.getContext('2d')!
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0)

    const markers = (now: number): Marker[] => {
      const styles = getComputedStyle(document.documentElement)
      const dislikedColor = styles.getPropertyValue('--map-disliked').trim()
      const likedColor = styles.getPropertyValue('--map-liked').trim()
      const profileColor = styles.getPropertyValue('--map-profile').trim()
      const out: Marker[] = []
      for (const p of profile?.map.disliked ?? []) out.push({ p: toUnit(p, box), color: dislikedColor, r: 4 })
      for (const p of profile?.map.liked ?? []) out.push({ p: toUnit(p, box), color: likedColor, r: 4.5 })
      const { from, to, started } = target.current
      if (to) {
        const t = from ? Math.min((now - started) / MOVE_MS, 1) : 1
        const k = ease(t)
        const at: Vec3 = from ? [0, 1, 2].map((i) => from[i] + (to[i] - from[i]) * k) as Vec3 : to
        shown.current = at
        out.push({ p: at, color: profileColor, r: 6, halo: true })
      } else {
        shown.current = null
      }
      return out
    }

    const draw = (now: number) => {
      const strokeColor = getComputedStyle(document.documentElement).getPropertyValue('--map-stroke').trim()
      const { yaw, pitch } = view.current
      ctx.clearRect(0, 0, width, HEIGHT)
      for (const { color, xyz } of groups) {
        ctx.fillStyle = color
        ctx.globalAlpha = 0.5
        for (let i = 0; i < xyz.length; i += 3) {
          const q = perspective(rotate([xyz[i], xyz[i + 1], xyz[i + 2]], yaw, pitch), width, HEIGHT)
          const s = 1.1 + q.depth * 0.9
          ctx.fillRect(q.x - s / 2, q.y - s / 2, s, s)
        }
      }
      ctx.globalAlpha = 1
      const projected = markers(now)
        .map((m) => ({ ...m, q: perspective(rotate(m.p, yaw, pitch), width, HEIGHT) }))
        .sort((a, b) => a.q.depth - b.q.depth) // дальние — первыми
      for (const { q, color, r, halo } of projected) {
        if (halo) {
          ctx.beginPath()
          ctx.arc(q.x, q.y, 13 * q.depth, 0, Math.PI * 2)
          ctx.fillStyle = 'rgba(255,255,255,0.14)'
          ctx.fill()
        }
        ctx.beginPath()
        ctx.arc(q.x, q.y, r * q.depth, 0, Math.PI * 2)
        ctx.fillStyle = color
        ctx.fill()
        ctx.lineWidth = 1.5
        ctx.strokeStyle = strokeColor
        ctx.stroke()
      }
    }

    let frame = 0
    let last = performance.now()
    let lastDraw = 0
    const loop = (now: number) => {
      const dt = (now - last) / 1000
      last = now
      const moving = target.current.to && now - target.current.started < MOVE_MS
      const auto = spinning && !drag.current && now > pausedUntil.current && !document.hidden
      if (auto) view.current.yaw += AUTO_SPEED * dt
      if (auto || moving || drag.current) {
        if (now - lastDraw >= 1000 / FPS || drag.current || moving) {
          draw(now)
          lastDraw = now
        }
        frame = requestAnimationFrame(loop)
      } else {
        draw(now)
        frame = 0
      }
    }
    redraw.current = () => {
      if (!frame) {
        last = performance.now()
        frame = requestAnimationFrame(loop)
      }
    }
    redraw.current()
    return () => {
      cancelAnimationFrame(frame)
      redraw.current = () => undefined
    }
  }, [groups, box, profile, width, spinning])

  const onPointerDown = (event: PointerEvent<HTMLCanvasElement>) => {
    event.currentTarget.setPointerCapture(event.pointerId)
    drag.current = { x: event.clientX, y: event.clientY, id: event.pointerId }
    redraw.current()
  }
  const onPointerMove = (event: PointerEvent<HTMLCanvasElement>) => {
    const d = drag.current
    if (!d || d.id !== event.pointerId) return
    view.current.yaw += (event.clientX - d.x) * 0.01
    view.current.pitch = Math.max(-1.45, Math.min(1.45, view.current.pitch + (event.clientY - d.y) * 0.01))
    drag.current = { ...d, x: event.clientX, y: event.clientY }
  }
  const onPointerUp = () => {
    drag.current = null
    pausedUntil.current = performance.now() + RESUME_AFTER_MS
    redraw.current()
  }

  const legend = [...colors.entries()].slice(0, 6)
  return (
    <div className="game-map">
      <div className="game-map__canvas" ref={wrapRef} style={{ height: HEIGHT }}>
        <canvas
          ref={canvasRef}
          className="game-map__3d"
          role="img"
          aria-label={`Трёхмерная карта ${map.points.length} игр: похожие лежат рядом. Отмечены понравившиеся, непонравившиеся и ваш профиль. Поворот — перетаскиванием.`}
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          onPointerCancel={onPointerUp}
          onDoubleClick={() => {
            view.current = { ...START }
            redraw.current()
          }}
        />
        <div className="game-map__controls">
          <button type="button" onClick={() => setSpinning((x) => !x)} aria-pressed={spinning} title="Автоповорот">
            {spinning ? '❚❚' : '▶'}
          </button>
          <button
            type="button"
            onClick={() => {
              view.current = { ...START }
              redraw.current()
            }}
            title="Сбросить вид"
          >
            ⟲
          </button>
        </div>
        {flat && <span className="game-map__flat">карта плоская: сервер не прислал третью ось</span>}
      </div>
      <div className="game-map__legend">
        <span>
          <i className="dot dot--profile" /> вы
        </span>
        <span>
          <i className="dot dot--liked" /> интересно
        </span>
        <span>
          <i className="dot dot--disliked" /> неинтересно
        </span>
        {legend.map(([genre, color]) => (
          <span key={genre}>
            <i className="dot" style={{ background: color }} /> {titles.get(genre) ?? genre}
          </span>
        ))}
      </div>
    </div>
  )
}
