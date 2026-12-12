import { describe, expect, it } from 'vitest'
import { GENRE_COLORS, frame3, genreColors, perspective, rotate, toUnit } from './mapMath'
import { parseRoute } from '../stand/routing'
import { formatDuration, plural } from '../ui/labels'

describe('карта игр', () => {
  it('цвета — самым частым жанрам', () => {
    const colors = genreColors([{ genre: 'casual' }, { genre: 'casual' }, { genre: 'race' }, {}])
    expect(colors.get('casual')).toBe(GENRE_COLORS[0])
    expect(colors.get('race')).toBe(GENRE_COLORS[1])
  })
})

describe('3D-карта', () => {
  it('облако в единичном кубе, форма сохраняется', () => {
    const points = Array.from({ length: 101 }, (_, i) => ({ x: i, y: i / 2, z: 0 }))
    const f = frame3(points)
    const far = toUnit({ x: 98, y: 49, z: 0 }, f)
    expect(far[0]).toBeCloseTo(1, 1) // x — самая длинная ось
    expect(far[1]).toBeCloseTo(0.48, 1) // y вдвое короче и не растянут
    expect(toUnit({ x: 50, y: 25 }, f)).toEqual([0, 0, 0]) // без z — плоская карта
  })

  it('поворот на 90° переводит x в глубину, длина не меняется', () => {
    const [x, y, z] = rotate([1, 0, 0], Math.PI / 2, 0)
    expect(x).toBeCloseTo(0)
    expect(y).toBeCloseTo(0)
    expect(Math.abs(z)).toBeCloseTo(1)
    const v = rotate([0.3, -0.4, 0.5], 1.1, -0.7)
    expect(Math.hypot(...v)).toBeCloseTo(Math.hypot(0.3, -0.4, 0.5))
  })

  it('перспектива: центр в середине, ближняя точка крупнее', () => {
    expect(perspective([0, 0, 0], 200, 100)).toMatchObject({ x: 100, y: 50, depth: 1 })
    expect(perspective([0, 0, 0.5], 200, 100).depth).toBeGreaterThan(perspective([0, 0, -0.5], 200, 100).depth)
    expect(perspective([0, 1, 0], 200, 100).y).toBeLessThan(50) // y вверх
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
