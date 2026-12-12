// Чистая математика 3D-карты игр (#57): цвета жанров, рамка облака, поворот и перспектива. Проверяется тестами.

// Различимые и спокойные цвета на тёмном фоне; жанры по убыванию числа точек.
export const GENRE_COLORS = ['#6f8cff', '#e0a14a', '#4fbf9f', '#d46aa8', '#9a7cf0', '#c9c25a', '#58b4d8', '#e07a6a']
export const OTHER_COLOR = '#5d5d6b'

export function genreColors(points: { genre?: string }[]): Map<string, string> {
  const counts = new Map<string, number>()
  for (const p of points) if (p.genre) counts.set(p.genre, (counts.get(p.genre) ?? 0) + 1)
  const ordered = [...counts.entries()].sort((a, b) => b[1] - a[1])
  return new Map(ordered.slice(0, GENRE_COLORS.length).map(([genre], i) => [genre, GENRE_COLORS[i]]))
}

export const ease = (t: number) => 1 - (1 - t) ** 3

// --- 3D-карта (#57) ---

export type Vec3 = [number, number, number]

export type Frame = { center: Vec3; scale: number }

function quantile(sorted: Float64Array, q: number): number {
  if (!sorted.length) return 0
  const i = Math.min(sorted.length - 1, Math.max(0, Math.round(q * (sorted.length - 1))))
  return sorted[i]
}

/**
 * Куда поставить облако: центр — середина 2–98 перцентилей по каждой оси, масштаб общий для всех осей
 * (форма облака сохраняется: третья компонента PCA обычно «тоньше»), выбросы не сжимают карту.
 */
export function frame3(points: { x: number; y: number; z?: number }[]): Frame {
  if (!points.length) return { center: [0, 0, 0], scale: 1 }
  const axes = (['x', 'y', 'z'] as const).map((k) => Float64Array.from(points, (p) => p[k] ?? 0).sort())
  const lo = axes.map((a) => quantile(a, 0.02))
  const hi = axes.map((a) => quantile(a, 0.98))
  const center = [0, 1, 2].map((i) => (lo[i] + hi[i]) / 2) as Vec3
  const half = Math.max(...[0, 1, 2].map((i) => (hi[i] - lo[i]) / 2), 1e-9)
  return { center, scale: 1 / half }
}

export function toUnit(p: { x: number; y: number; z?: number }, f: Frame): Vec3 {
  return [(p.x - f.center[0]) * f.scale, (p.y - f.center[1]) * f.scale, ((p.z ?? 0) - f.center[2]) * f.scale]
}

/** Поворот: yaw — вокруг вертикальной оси, pitch — наклон вокруг горизонтальной. */
export function rotate([x, y, z]: Vec3, yaw: number, pitch: number): Vec3 {
  const cy = Math.cos(yaw)
  const sy = Math.sin(yaw)
  const x1 = x * cy + z * sy
  const z1 = -x * sy + z * cy
  const cp = Math.cos(pitch)
  const sp = Math.sin(pitch)
  return [x1, y * cp - z1 * sp, y * sp + z1 * cp]
}

export const CAMERA = 3.2 // расстояние камеры до центра облака (в радиусах облака)

/** Перспектива в пиксели: y вверх, ближние точки крупнее (depth > 1 — ближе среднего). */
export function perspective([x, y, z]: Vec3, width: number, height: number) {
  const k = CAMERA / (CAMERA - z)
  const f = Math.min(width, height) * 0.3 // облако с поворотом и перспективой целиком в кадре
  return { x: width / 2 + x * f * k, y: height / 2 - y * f * k, depth: k }
}
