import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { Profile } from '../api/types'
import { expectNoA11yViolations } from '../tests/testA11y'
import { ProfileView } from './ProfileView'

const PROFILE: Profile = {
  stage: 'personal',
  shown_count: 5,
  liked_count: 3,
  disliked_count: 2,
  genres: [
    { name: 'puzzles', title: 'Головоломки', affinity: 0.72 },
    { name: 'race', title: 'Гонки', affinity: -0.35 },
  ],
  keywords: [{ word: 'логика', weight: 0.9 }],
  closest_games: [{ app_id: 272081, title: 'Разбери Кубик', similarity: 0.88 }],
  map: { liked: [], disliked: [], profile: { x: 0.1, y: 0.2 } },
}

describe('ProfileView', () => {
  it('renders stage, counters, genres, keywords, and closest games', async () => {
    const { container } = render(<ProfileView profile={PROFILE} />)
    expect(screen.getByText(/выдача по ответам/)).toBeInTheDocument()
    expect(screen.getByText('Головоломки')).toBeInTheDocument()
    expect(screen.getByText('логика')).toBeInTheDocument()
    expect(screen.getByText('Разбери Кубик')).toBeInTheDocument()
    await expectNoA11yViolations(container)
  })
})
