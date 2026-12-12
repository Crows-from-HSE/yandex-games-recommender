import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { GameMap } from '../api/types'
import { expectNoA11yViolations } from '../tests/testA11y'
import { GameMap3D } from './GameMap3D'

const MAP: GameMap = {
  version: '1',
  points: [
    { app_id: 1, genre: 'puzzles', x: -1, y: -1, z: 0.2 },
    { app_id: 2, genre: 'race', x: 1, y: 1, z: -0.2 },
  ],
}

describe('GameMap3D', () => {
  it('renders 3D canvas with accessible label, controls, and legend', async () => {
    const { container } = render(
      <GameMap3D
        map={MAP}
        profile={null}
        genres={[
          { name: 'puzzles', title: 'Головоломки', games: 10 },
          { name: 'race', title: 'Гонки', games: 5 },
        ]}
      />,
    )
    expect(screen.getByRole('img', { name: /Трёхмерная карта 2 игр/ })).toBeInTheDocument()
    expect(screen.getByText('вы')).toBeInTheDocument()
    expect(screen.getByText('интересно')).toBeInTheDocument()
    await expectNoA11yViolations(container)
  })
})
