import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { GameMap } from '../api/types'
import { expectNoA11yViolations } from '../tests/testA11y'
import { GameMapCanvas } from './GameMapCanvas'

const MAP: GameMap = {
  version: '1',
  points: [
    { app_id: 1, genre: 'puzzles', x: -1, y: -1 },
    { app_id: 2, genre: 'race', x: 1, y: 1 },
  ],
}

describe('GameMapCanvas', () => {
  it('renders canvas with accessible label and legend', async () => {
    const { container } = render(
      <GameMapCanvas
        map={MAP}
        profile={null}
        genres={[
          { name: 'puzzles', title: 'Головоломки', games: 10 },
          { name: 'race', title: 'Гонки', games: 5 },
        ]}
      />,
    )
    expect(screen.getByRole('img', { name: /Карта 2 игр/ })).toBeInTheDocument()
    expect(screen.getByText('вы')).toBeInTheDocument()
    expect(screen.getByText('интересно')).toBeInTheDocument()
    await expectNoA11yViolations(container)
  })
})
