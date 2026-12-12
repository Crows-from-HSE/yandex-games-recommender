import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import type { Stand } from '../../stand/useStand'
import { expectNoA11yViolations } from '../../tests/testA11y'
import { LikedScreen } from './LikedScreen'

describe('LikedScreen', () => {
  it('loads and displays liked games and history', async () => {
    const card = { app_id: 272081, title: 'Разбери Кубик', description: '', genres: ['puzzles'], tags: [], image: null }
    const stand = {
      api: {
        sessionState: vi.fn().mockResolvedValue({
          session_id: 's1',
          mode: 'personal',
          manual_mode: false,
          selected_genres: [],
          profile: {
            stage: 'cold',
            shown_count: 1,
            liked_count: 1,
            disliked_count: 0,
            genres: [],
            closest_games: [],
            map: { liked: [], disliked: [], profile: null },
          },
          liked: [card],
          shown: [{ position: 1, answer: 'interesting', result: true, card }],
        }),
        results: vi.fn().mockResolvedValue([{ app_id: 272081, liked: true, played_seconds: 95 }]),
      },
      session: { session_id: 's1', mode: 'personal', manual_mode: false, selected_genres: [] },
      cardFor: vi.fn().mockResolvedValue(null),
      rate: vi.fn(),
    } as unknown as Stand

    const { container } = render(<LikedScreen stand={stand} />)
    expect(await screen.findByRole('heading', { name: 'Понравившиеся' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Разбери Кубик' })).toBeInTheDocument()
    await expectNoA11yViolations(container)
  })
})
