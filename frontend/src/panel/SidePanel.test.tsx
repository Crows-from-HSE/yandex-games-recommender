import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import type { Stand } from '../stand/useStand'
import { expectNoA11yViolations } from '../tests/testA11y'
import { SidePanel } from './SidePanel'

function makeStand(): Stand {
  return {
    view: 'feed',
    mock: false,
    api: {
      map: vi.fn().mockResolvedValue({ points: [] }),
      genres: vi.fn().mockResolvedValue([]),
      profile: vi.fn().mockResolvedValue({
        stage: 'cold',
        shown_count: 1,
        liked_count: 0,
        disliked_count: 0,
        genres: [],
        keywords: [],
        closest_games: [],
        map: { liked: [], disliked: [], profile: null },
        vector: { content: [0.1], cf: [0.2], norm: 0.22 },
      }),
    } as unknown as Stand['api'],
    session: { session_id: 's1', mode: 'personal', manual_mode: false, selected_genres: [] },
    profile: {
      stage: 'cold',
      shown_count: 1,
      liked_count: 0,
      disliked_count: 0,
      genres: [],
      keywords: [],
      closest_games: [],
      map: { liked: [], disliked: [], profile: null },
    },
    explanation: null,
    current: null,
    error: null,
    cardFor: vi.fn().mockResolvedValue(null),
  } as unknown as Stand
}

describe('SidePanel', () => {
  it('renders panel sections and toggles jury vector section', async () => {
    const stand = makeStand()
    const { container } = render(<SidePanel stand={stand} jury={true} />)

    expect(screen.getByRole('complementary', { name: 'Как модель видит вас' })).toBeInTheDocument()
    expect(await screen.findByText('Сырой вектор профиля')).toBeInTheDocument()

    const toggle = screen.getByRole('button', { name: /Почему эта игра/i })
    fireEvent.click(toggle)
    expect(toggle).toHaveAttribute('aria-expanded', 'true')
    await expectNoA11yViolations(container)
  })
})
