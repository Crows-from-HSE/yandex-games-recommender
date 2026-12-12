import type { Basis, Explanation, Mode, Stage } from '../api/types'

export const BASIS: Record<Basis, { label: string; hint: string }> = {
  history: { label: 'История', hint: 'после понравившихся игр игроки часто идут в эту (SASRec)' },
  preferences: { label: 'Предпочтения', hint: 'похожа на понравившиеся — профиль в векторах' },
  genres: { label: 'Жанры', hint: 'пока нет «интересно» — очередь из выбранных жанров' },
  popular: { label: 'Популярное', hint: 'нет ни жанров, ни ответов — или режим без модели' },
  quality: { label: 'Качество', hint: 'подняли хорошие оценки игроков' },
}

export const STAGE: Record<Stage, string> = {
  popular: 'популярное',
  genres: 'по жанрам',
  personal: 'по ответам',
}

export const MODE: Record<Mode, string> = {
  personal: 'Наша модель',
  base: 'Популярное',
}

type Group = Explanation['reasons'][number]['group']

export const GROUP: Record<Group, string> = {
  formula: 'формула',
  sequence: 'история',
  liked: '«интересно»',
  disliked: '«неинтересно»',
  genres: 'жанры',
  game: 'игра',
  session: 'сессия',
}

const number = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 2 })
const percent = new Intl.NumberFormat('ru-RU', { style: 'percent', maximumFractionDigits: 0 })

export const formatNumber = (x: number) => number.format(x)
export const formatPercent = (x: number) => percent.format(x)
export const formatSigned = (x: number) => (x > 0 ? '+' : x < 0 ? '−' : '') + number.format(Math.abs(x))

export function formatDuration(seconds: number | null | undefined): string {
  if (seconds == null) return '—'
  if (seconds < 60) return `${Math.round(seconds)} с`
  const minutes = Math.floor(seconds / 60)
  return minutes < 60 ? `${minutes} мин` : `${Math.floor(minutes / 60)} ч ${minutes % 60} мин`
}

export function plural(n: number, one: string, few: string, many: string): string {
  const mod10 = n % 10
  const mod100 = n % 100
  if (mod10 === 1 && mod100 !== 11) return one
  if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) return few
  return many
}
