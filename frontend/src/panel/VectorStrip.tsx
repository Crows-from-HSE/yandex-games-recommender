import { useEffect, useMemo, useRef, useState, type PointerEvent } from 'react'
import type { Profile } from '../api/types'
import { formatNumber, formatPercent, formatSigned } from '../ui/labels'
import './VectorStrip.css'

type Vector = NonNullable<Profile['vector']>

/** Режим «для жюри»: двуполярный профиль по осям, баланс контент/CF и сила профиля (L2-норма). */
export function VectorStrip({ vector }: { vector: Vector }) {
  const scale = Math.max(...vector.content.map(Math.abs), ...vector.cf.map(Math.abs), 1e-9)

  const { contentShare, cfShare } = useMemo(() => {
    const contentEnergy = vector.content.reduce((acc, v) => acc + v * v, 0)
    const cfEnergy = vector.cf.reduce((acc, v) => acc + v * v, 0)
    const total = contentEnergy + cfEnergy
    if (total <= 0) return { contentShare: 0, cfShare: 0 }
    return { contentShare: contentEnergy / total, cfShare: cfEnergy / total }
  }, [vector])

  return (
    <div className="vector">
      <div className="vector__legend">
        <span className="vector__legend-item">
          <i className="vector__swatch vector__swatch--up" aria-hidden="true" />
          вверх (+) притягивает
        </span>
        <span className="vector__legend-item">
          <i className="vector__swatch vector__swatch--down" aria-hidden="true" />
          вниз (−) отталкивает
        </span>
      </div>

      <Strip values={vector.content} scale={scale} label={`Контент (описание, жанры, теги) · ${vector.content.length} осей`} />
      <Strip values={vector.cf} scale={scale} label={`Поведение (истории игроков) · ${vector.cf.length} осей`} />

      <div className="vector__metrics">
        <div>
          <span className="muted">Баланс сигнала</span>
          <strong>
            Контент {formatPercent(contentShare)} · Истории {formatPercent(cfShare)}
          </strong>
        </div>
        {vector.norm != null && (
          <div>
            <span className="muted">Сила профиля (L2-норма)</span>
            <strong>{formatNumber(vector.norm)}</strong>
          </div>
        )}
      </div>
    </div>
  )
}

function Strip({ values, scale, label }: { values: number[]; scale: number; label: string }) {
  const ref = useRef<HTMLCanvasElement>(null)
  const [hover, setHover] = useState<number | null>(null)
  const [themeTick, setThemeTick] = useState(0)
  const [cssWidth, setCssWidth] = useState(480)

  const min = useMemo(() => (values.length ? Math.min(...values) : 0), [values])
  const max = useMemo(() => (values.length ? Math.max(...values) : 0), [values])

  useEffect(() => {
    const observer = new MutationObserver(() => setThemeTick((t) => t + 1))
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] })
    return () => observer.disconnect()
  }, [])

  useEffect(() => {
    const canvas = ref.current
    if (!canvas) return
    const observer = new ResizeObserver(([entry]) => {
      const w = Math.round(entry.contentRect.width)
      if (w > 0) setCssWidth(w)
    })
    observer.observe(canvas)
    return () => observer.disconnect()
  }, [])

  useEffect(() => {
    const canvas = ref.current
    if (!canvas || values.length === 0) return
    const dpr = window.devicePixelRatio || 1
    const height = 48
    const mid = height / 2
    canvas.width = Math.round(cssWidth * dpr)
    canvas.height = Math.round(height * dpr)
    const ctx = canvas.getContext('2d')
    if (!ctx) return
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0)

    const styles = getComputedStyle(document.documentElement)
    const upColor = styles.getPropertyValue('--yes').trim()
    const downColor = styles.getPropertyValue('--no').trim()
    const lineColor = styles.getPropertyValue('--control-border').trim()
    const accentColor = styles.getPropertyValue('--accent').trim()

    ctx.clearRect(0, 0, cssWidth, height)
    ctx.fillStyle = lineColor
    ctx.globalAlpha = 0.45
    ctx.fillRect(0, mid, cssWidth, 1)
    ctx.globalAlpha = 1

    const slot = cssWidth / values.length
    const gap = slot >= 3 ? 1 : slot >= 1.6 ? 0.5 : 0
    const barW = Math.max(0.8, slot - gap)

    values.forEach((v, i) => {
      if (v === 0 && hover !== i) return
      const h = Math.max(2, Math.round((Math.abs(v) / scale) * (mid - 3)))
      const x = i * slot + gap / 2
      ctx.fillStyle = hover === i ? accentColor : v >= 0 ? upColor : downColor
      if (v >= 0) {
        ctx.fillRect(x, mid - h, barW, h)
      } else {
        ctx.fillRect(x, mid + 1, barW, h)
      }
    })
  }, [values, scale, hover, themeTick, cssWidth])

  const onPointerMove = (event: PointerEvent<HTMLCanvasElement>) => {
    const canvas = ref.current
    if (!canvas || values.length === 0) return
    const rect = canvas.getBoundingClientRect()
    if (rect.width <= 0) return
    const ratio = (event.clientX - rect.left) / rect.width
    const index = Math.min(values.length - 1, Math.max(0, Math.floor(ratio * values.length)))
    setHover(index)
  }

  return (
    <figure className="vector__strip">
      <canvas
        ref={ref}
        role="img"
        aria-label={`${label}: вверх — положительные значения, вниз — отрицательные`}
        onPointerMove={onPointerMove}
        onPointerLeave={() => setHover(null)}
      />
      <figcaption>
        <span>{label}</span>
        <span className="vector__readout">
          {hover != null ? `ось #${hover}: ${formatSigned(values[hover])}` : `${formatSigned(min)} … ${formatSigned(max)}`}
        </span>
      </figcaption>
    </figure>
  )
}
