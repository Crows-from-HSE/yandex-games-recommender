import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { expectNoA11yViolations } from '../tests/testA11y'
import { VectorStrip } from './VectorStrip'

describe('VectorStrip', () => {
  it('renders content and cf strips with vector norm', async () => {
    const { container } = render(
      <VectorStrip
        vector={{
          content: [0.5, -0.2, 0.1],
          cf: [0.3, -0.4],
          norm: 0.75,
        }}
      />,
    )
    expect(screen.getByText(/описание, жанры, теги · 3/)).toBeInTheDocument()
    expect(screen.getByText(/истории игроков · 2/)).toBeInTheDocument()
    expect(screen.getByText(/Норма вектора:/)).toBeInTheDocument()
    await expectNoA11yViolations(container)
  })
})
