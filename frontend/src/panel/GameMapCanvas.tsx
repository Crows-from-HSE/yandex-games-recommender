import { useEffect, useMemo, useRef, useState } from 'react'
import type { GameMap, Genre, Profile } from '../api/types'
import { OTHER_COLOR, bounds, ease, genreColors, project } from './mapMath'
import './GameMapCanvas.css'

type Props = { map: GameMap; profile: Profile | null; genres: Genre[] }

const HEIGHT = 260
const MOVE_MS = 700

/**
 * Карта игр: все точки из GET /api/map (canvas — их до 20 тыс.), поверх — понравившиеся, непонравившиеся
 * и точка профиля, которая плавно переезжает после каждого ответа.
 */
export function GameMapCanvas({ map, profile, genres }: Props) {
  const wrapRef = useRef<HTMLDivElement>(null)
  const baseRef = useRef<HTMLCanvasElement>(null)
  const topRef = useRef<HTMLCanvasElement>(null)
  const [width, setWidth] = useState(0)
  const shownPoint = useRef<{ x: number; y: number } | null>(null)

  const box = useMemo(() => bounds(map.points), [map])
  const colors = useMemo(() => genreColors(map.points), [map])
  const titles = useMemo(() => new Map(genres.map((g) => [g.name, g.title])), [genres])

  useEffect(() => {
    const wrap = wrapRef.current
    if (!wrap) return
    const observer = new ResizeObserver(([entry]) => setWidth(Math.round(entry.contentRect.width)))
    observer.observe(wrap)
    return () => observer.disconnect()
  }, [])

  // Фон: точки игр рисуются один раз на размер.
  useEffect(() => {
    const canvas = baseRef.current
    if (!canvas || !width) return
    const ctx = setup(canvas, width, HEIGHT)
    ctx.clearRect(0, 0, width, HEIGHT)
    for (const point of map.points) {
      const { x, y } = project(point, box, width, HEIGHT)
      ctx.fillStyle = colors.get(point.genre ?? '') ?? OTHER_COLOR
      ctx.globalAlpha = 0.55
      ctx.fillRect(x - 1, y - 1, 2, 2)
    }
    ctx.globalAlpha = 1
  }, [map, box, colors, width])

  // Поверх: ответы игрока и точка профиля с анимацией.
  useEffect(() => {
    const canvas = topRef.current
    if (!canvas || !width) return
    const ctx = setup(canvas, width, HEIGHT)
    const raw = profile?.map.profile
    const target = raw?.x != null && raw.y != null ? { x: raw.x, y: raw.y } : null
    const from = shownPoint.current ?? target
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    const started = performance.now()
    let frame = 0

    const draw = (now: number) => {
      const styles = getComputedStyle(document.documentElement)
      const likedColor = styles.getPropertyValue('--map-liked').trim()
      const dislikedColor = styles.getPropertyValue('--map-disliked').trim()
      const profileColor = styles.getPropertyValue('--map-profile').trim()
      const strokeColor = styles.getPropertyValue('--map-stroke').trim()
      const t = reduced || !from || !target ? 1 : Math.min((now - started) / MOVE_MS, 1)
      ctx.clearRect(0, 0, width, HEIGHT)
      for (const p of profile?.map.disliked ?? []) marker(ctx, project(p, box, width, HEIGHT), dislikedColor, 4, strokeColor)
      for (const p of profile?.map.liked ?? []) marker(ctx, project(p, box, width, HEIGHT), likedColor, 4.5, strokeColor)
      if (target && from) {
        const k = ease(t)
        const current = { x: from.x + (target.x - from.x) * k, y: from.y + (target.y - from.y) * k }
        shownPoint.current = current
        const pixel = project(current, box, width, HEIGHT)
        ctx.beginPath()
        ctx.arc(pixel.x, pixel.y, 12, 0, Math.PI * 2)
        ctx.fillStyle = 'rgba(255,255,255,0.14)'
        ctx.fill()
        marker(ctx, pixel, profileColor, 6, strokeColor)
      } else {
        shownPoint.current = null
      }
      if (t < 1) frame = requestAnimationFrame(draw)
    }
    frame = requestAnimationFrame(draw)
    return () => cancelAnimationFrame(frame)
  }, [profile, box, width])

  const legend = [...colors.entries()].slice(0, 6)
  return (
    <div className="game-map">
      <div className="game-map__canvas" ref={wrapRef} style={{ height: HEIGHT }}>
        <canvas ref={baseRef} aria-hidden="true" />
        <canvas
          ref={topRef}
          role="img"
          aria-label={`Карта ${map.points.length} игр: похожие лежат рядом. Отмечены понравившиеся, непонравившиеся и ваш профиль.`}
        />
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

function setup(canvas: HTMLCanvasElement, width: number, height: number) {
  const dpr = window.devicePixelRatio || 1
  canvas.width = Math.round(width * dpr)
  canvas.height = Math.round(height * dpr)
  canvas.style.width = `${width}px`
  canvas.style.height = `${height}px`
  const ctx = canvas.getContext('2d')!
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
  return ctx
}

function marker(ctx: CanvasRenderingContext2D, p: { x: number; y: number }, color: string, r: number, stroke: string) {
  ctx.beginPath()
  ctx.arc(p.x, p.y, r, 0, Math.PI * 2)
  ctx.fillStyle = color
  ctx.fill()
  ctx.lineWidth = 1.5
  ctx.strokeStyle = stroke
  ctx.stroke()
}
