import { useEffect, useRef } from 'react'
import type { Profile } from '../api/types'
import { formatNumber } from '../ui/labels'
import './VectorStrip.css'

type Vector = NonNullable<Profile['vector']>

/** Режим «для жюри»: сырой вектор профиля — 256 чисел описания и 128 чисел историй игроков тепловой полоской. */
export function VectorStrip({ vector }: { vector: Vector }) {
  const scale = Math.max(...vector.content.map(Math.abs), ...vector.cf.map(Math.abs), 1e-9)
  return (
    <div className="vector">
      <Strip values={vector.content} scale={scale} label={`описание, жанры, теги · ${vector.content.length}`} />
      <Strip values={vector.cf} scale={scale} label={`истории игроков · ${vector.cf.length}`} />
      {vector.norm != null && <p className="muted small">Норма вектора: {formatNumber(vector.norm)}</p>}
    </div>
  )
}

function Strip({ values, scale, label }: { values: number[]; scale: number; label: string }) {
  const ref = useRef<HTMLCanvasElement>(null)
  useEffect(() => {
    const canvas = ref.current
    if (!canvas) return
    canvas.width = values.length
    canvas.height = 1
    const ctx = canvas.getContext('2d')!
    values.forEach((v, i) => {
      const t = Math.min(Math.abs(v) / scale, 1)
      // синий — минус, красный — плюс, прозрачность — модуль
      ctx.fillStyle = v >= 0 ? `rgba(255, 110, 90, ${t})` : `rgba(90, 150, 255, ${t})`
      ctx.fillRect(i, 0, 1, 1)
    })
  }, [values, scale])
  return (
    <figure className="vector__strip">
      <canvas ref={ref} role="img" aria-label={`${label}: синий — отрицательные значения, красный — положительные`} />
      <figcaption>{label}</figcaption>
    </figure>
  )
}
