import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import type { Explanation } from '../api/types'
import { expectNoA11yViolations } from '../tests/testA11y'
import { ExplanationView } from './ExplanationView'

const EXPLANATION: Explanation = {
  app_id: 272081,
  title: 'Разбери Кубик',
  position: 1,
  basis: 'preferences',
  summary: 'Похожа на любимые головоломки',
  reasons: [{ feature: 'genre_puzzles', title: 'Жанр: Головоломки', group: 'genres', contribution: 0.42 }],
  similar_to: [{ app_id: 100, title: 'Башня', similarity: 0.85 }],
  sequence: {
    input: [{ app_id: 100, title: 'Башня' }],
    rank: 4,
  },
  alternatives: [{ app_id: 200, title: 'Судоку', final: 0.7 }],
  scores: {
    candidate_rank: 4,
    candidates: 100,
    ranker: 0.91,
    final: 0.91,
  },
}

describe('ExplanationView', () => {
  it('renders summary, basis, reasons, and scores', async () => {
    const cardFor = vi.fn().mockResolvedValue(null)
    const { container } = render(<ExplanationView explanation={EXPLANATION} cardFor={cardFor} />)

    expect(screen.getByText('Похожа на любимые головоломки')).toBeInTheDocument()
    expect(screen.getByText('Жанр: Головоломки')).toBeInTheDocument()
    expect(screen.getByText('Башня', { selector: '.similar__title' })).toBeInTheDocument()
    await expectNoA11yViolations(container)
  })
})
