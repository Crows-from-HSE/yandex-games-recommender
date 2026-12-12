import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { expectNoA11yViolations } from '../tests/testA11y'
import { VectorStrip } from './VectorStrip'

describe('VectorStrip', () => {
  it('renders bipolar strips, signal balance, and L2 norm', async () => {
    const { container } = render(
      <VectorStrip
        vector={{
          content: [0.5, -0.2, 0.1],
          cf: [0.3, -0.4],
          norm: 0.75,
        }}
      />,
    )
    expect(screen.getByText(/Контент \(описание, жанры, теги\) · 3 осей/)).toBeInTheDocument()
    expect(screen.getByText(/Поведение \(истории игроков\) · 2 осей/)).toBeInTheDocument()
    expect(screen.getByText(/Баланс сигнала/)).toBeInTheDocument()
    expect(screen.getByText(/Сила профиля \(L2-норма\)/)).toBeInTheDocument()
    expect(screen.getByText('0,75')).toBeInTheDocument()
    await expectNoA11yViolations(container)
  })
})
