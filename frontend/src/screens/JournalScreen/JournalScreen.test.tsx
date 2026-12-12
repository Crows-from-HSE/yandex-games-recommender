import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import type { Api } from '../../api/client'
import { expectNoA11yViolations } from '../../tests/testA11y'
import { JournalScreen } from './JournalScreen'

describe('JournalScreen', () => {
  it('shows every kind of event, newest first', async () => {
    const api = {
      journal: vi.fn().mockResolvedValue({
        session_id: 's',
        events: [
          { at: '2026-12-12T10:00:00Z', kind: 'impression', position: 1, app_id: 1, title: 'Гонки' },
          { at: '2026-12-12T10:00:05Z', kind: 'answer', app_id: 1, title: 'Гонки', answer: 'interesting' },
          { at: '2026-12-12T10:00:09Z', kind: 'launch', app_id: 1, title: 'Гонки', source: 'link' },
          { at: '2026-12-12T10:01:00Z', kind: 'result', app_id: 1, title: 'Гонки', liked: true, played_seconds: 51 },
          { at: '2026-12-12T10:02:00Z', kind: 'genres', genres: ['puzzles'], replaced_app_id: 2 },
        ],
      }),
      genres: vi.fn().mockResolvedValue([{ name: 'puzzles', title: 'Головоломки', games: 10 }]),
    } as unknown as Api

    const { container } = render(<JournalScreen api={api} sessionId="s" />)
    expect(await screen.findByRole('heading', { name: 'Журнал сессии' })).toBeInTheDocument()
    const rows = screen.getAllByRole('row').slice(1)
    expect(rows.map((r) => r.children[1].textContent)).toEqual([
      'Смена жанров',
      'Результат игры',
      'Переход в игру',
      'Ответ',
      'Показ',
    ])
    expect(await screen.findByText('Головоломки · карточку без ответа подобрали заново')).toBeInTheDocument()
    expect(screen.getByText('ссылкой на Яндекс Игры')).toBeInTheDocument()
    expect(screen.getByText('понравилась · 51 с')).toBeInTheDocument()
    await expectNoA11yViolations(container)
  })
})
