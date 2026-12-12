import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import type { Api } from '../../api/client'
import { expectNoA11yViolations } from '../../tests/testA11y'
import { StatsScreen } from './StatsScreen'

describe('StatsScreen', () => {
  it('renders live A/B comparison table', async () => {
    const api = {
      stats: vi.fn().mockResolvedValue({
        modes: [
          { mode: 'personal', sessions: 12, cards: 80, interesting_share: 0.45, results: 5, liked_share: 0.8, median_played_seconds: 95 },
          { mode: 'base', sessions: 10, cards: 70, interesting_share: 0.3, results: 4, liked_share: 0.5, median_played_seconds: 60 },
        ],
      }),
      health: vi.fn().mockResolvedValue({
        status: 'ok',
        model: {
          built_at: '2026-12-12T00:00:00Z',
          games: 19548,
          ranker: true,
          sequence: true,
          artifacts_version: 6,
        },
      }),
    } as unknown as Api

    const { container } = render(<StatsScreen api={api} />)
    expect(await screen.findByRole('heading', { name: 'Живой тест' })).toBeInTheDocument()
    expect(screen.getAllByRole('table')).toHaveLength(2)
    expect(screen.getByText('Наша модель')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Текущая модель' })).toBeInTheDocument()
    await expectNoA11yViolations(container)
  })
})
