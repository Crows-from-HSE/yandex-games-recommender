import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import type { Card } from '../../api/types'
import { expectNoA11yViolations } from '../../tests/testA11y'
import { PlayView } from './PlayView'

const CARD: Card = {
  app_id: 96247,
  title: 'Foosball',
  description: 'Настольный футбол',
  genres: ['sport'],
  image: null,
  play_url: 'https://yandex.ru/games/app/96247',
  rating: 4.5,
  rating_count: 100,
}

describe('PlayView', () => {
  it('renders game section and forwards close/rate callbacks', async () => {
    const onClose = vi.fn()
    const onRate = vi.fn()
    const { container } = render(<PlayView card={CARD} onClose={onClose} onRate={onRate} />)

    expect(screen.getByRole('region', { name: 'Игра «Foosball»' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /К карточке/i }))
    expect(onClose).toHaveBeenCalledTimes(1)

    fireEvent.click(screen.getByRole('button', { name: 'Да' }))
    expect(onRate).toHaveBeenCalledWith(true, expect.any(Number))
    await expectNoA11yViolations(container)
  })
})
