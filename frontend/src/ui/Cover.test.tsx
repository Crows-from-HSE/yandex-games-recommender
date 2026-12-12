import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { expectNoA11yViolations } from '../tests/testA11y'
import { Cover, MiniCover } from './Cover'

describe('Cover', () => {
  it('renders an empty placeholder when src is missing', async () => {
    const { container } = render(<Cover src={null} />)
    expect(container.querySelector('.cover--empty')).toBeInTheDocument()
    await expectNoA11yViolations(container)
  })

  it('falls back to placeholder when image fails to load', () => {
    const { container } = render(<Cover src="https://example.com/game.png" alt="Обложка" />)
    const img = screen.getByRole('img', { name: 'Обложка' })
    fireEvent.error(img)
    expect(container.querySelector('.cover--empty')).toBeInTheDocument()
  })

  it('renders MiniCover with mini modifier', async () => {
    const cardFor = async () => ({
      app_id: 1,
      title: 'Mini',
      image: 'https://example.com/a.png',
      description: '',
      genres: [],
      play_url: 'https://yandex.ru/games/app/1',
    })
    const { container } = render(<MiniCover appId={1} title="Mini" cardFor={cardFor} />)
    expect(container.querySelector('.cover--mini')).toBeInTheDocument()
  })
})
