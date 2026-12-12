// Чистая математика карты игр: границы, проекция в пиксели, цвета жанров. Проверяется тестами.

export type Bounds = { minX: number; maxX: number; minY: number; maxY: number }

export function bounds(points: { x: number; y: number }[]): Bounds {
  if (!points.length) return { minX: -1, maxX: 1, minY: -1, maxY: 1 }
  let minX = Infinity
  let maxX = -Infinity
  let minY = Infinity
  let maxY = -Infinity
  for (const p of points) {
    minX = Math.min(minX, p.x)
    maxX = Math.max(maxX, p.x)
    minY = Math.min(minY, p.y)
    maxY = Math.max(maxY, p.y)
  }
  const padX = (maxX - minX || 1) * 0.04
  const padY = (maxY - minY || 1) * 0.04
  return { minX: minX - padX, maxX: maxX + padX, minY: minY - padY, maxY: maxY + padY }
}

/** Точка карты → пиксели canvas (ось y вверх, как на графике). */
export function project(p: { x: number; y: number }, b: Bounds, width: number, height: number) {
  return {
    x: ((p.x - b.minX) / (b.maxX - b.minX)) * width,
    y: height - ((p.y - b.minY) / (b.maxY - b.minY)) * height,
  }
}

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
