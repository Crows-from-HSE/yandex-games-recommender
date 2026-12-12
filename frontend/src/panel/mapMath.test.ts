import { describe, expect, it } from 'vitest'
import { GENRE_COLORS, bounds, genreColors, project } from './mapMath'
import { parseRoute } from '../stand/routing'
import { formatDuration, plural } from '../ui/labels'

describe('карта игр', () => {
  const points = [
    { x: -1, y: -2 },
    { x: 1, y: 2 },
  ]

  it('границы с полями', () => {
    const b = bounds(points)
    expect(b.minX).toBeLessThan(-1)
    expect(b.maxY).toBeGreaterThan(2)
    expect(bounds([])).toEqual({ minX: -1, maxX: 1, minY: -1, maxY: 1 })
  })

  it('проекция: ось y вверх', () => {
    const b = { minX: 0, maxX: 10, minY: 0, maxY: 10 }
    expect(project({ x: 0, y: 0 }, b, 100, 50)).toEqual({ x: 0, y: 50 })
    expect(project({ x: 10, y: 10 }, b, 100, 50)).toEqual({ x: 100, y: 0 })
  })

  it('цвета — самым частым жанрам', () => {
    const colors = genreColors([{ genre: 'casual' }, { genre: 'casual' }, { genre: 'race' }, {}])
    expect(colors.get('casual')).toBe(GENRE_COLORS[0])
    expect(colors.get('race')).toBe(GENRE_COLORS[1])
  })
})

describe('мелочи интерфейса', () => {
  it('экраны по адресу', () => {
    expect(parseRoute('')).toBe('feed')
    expect(parseRoute('#/liked')).toBe('liked')
    expect(parseRoute('#/stats')).toBe('stats')
    expect(parseRoute('#/nope')).toBe('feed')
  })

  it('время и склонения', () => {
    expect(formatDuration(null)).toBe('—')
    expect(formatDuration(45)).toBe('45 с')
    expect(formatDuration(240)).toBe('4 мин')
    expect(plural(1, 'игра', 'игры', 'игр')).toBe('игра')
    expect(plural(3, 'игра', 'игры', 'игр')).toBe('игры')
    expect(plural(11, 'игра', 'игры', 'игр')).toBe('игр')
  })
})
