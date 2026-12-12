import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import type { Card } from '../../api/types'
import { expectNoA11yViolations } from '../../tests/testA11y'
import { CardView } from './CardView'

const CARD: Card = {
  app_id: 272081,
  title: 'Разбери Кубик',
  description: 'Длинное описание игры для проверки сворачивания и разворачивания текста.',
  genres: ['puzzles', 'casual'],
  image: null,
  play_url: 'https://yandex.ru/games/app/272081',
  rating: 4.5,
  rating_count: 1200,
}

describe('CardView', () => {
  it('renders card info, triggers actions, and supports keyboard arrows', async () => {
    const onAnswer = vi.fn()
    const onPlay = vi.fn()
    const { container } = render(<CardView card={CARD} position={1} busy={false} onAnswer={onAnswer} onPlay={onPlay} />)

    expect(screen.getByRole('heading', { name: 'Разбери Кубик' })).toBeInTheDocument()
    expect(screen.getByText('Карточка 1')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Читать полностью' }))
    expect(screen.getByRole('button', { name: 'Свернуть' })).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Неинтересно' }))
    fireEvent.click(screen.getByRole('button', { name: 'Интересно' }))
    fireEvent.click(screen.getByRole('button', { name: 'Играть' }))
    expect(onAnswer).toHaveBeenNthCalledWith(1, 'not_interesting')
    expect(onAnswer).toHaveBeenNthCalledWith(2, 'interesting')
    expect(onPlay).toHaveBeenCalledTimes(1)

    fireEvent.keyDown(document.body, { key: 'ArrowLeft' })
    fireEvent.keyDown(document.body, { key: 'ArrowRight' })
    expect(onAnswer).toHaveBeenNthCalledWith(3, 'not_interesting')
    expect(onAnswer).toHaveBeenNthCalledWith(4, 'interesting')

    await expectNoA11yViolations(container)
  })

  it('updates card in place without remounting and resets expanded description', () => {
    const onAnswer = vi.fn()
    const onPlay = vi.fn()
    const { container, rerender } = render(
      <CardView card={CARD} position={1} busy={false} onAnswer={onAnswer} onPlay={onPlay} />,
    )

    const articleBefore = container.querySelector('article')
    fireEvent.click(screen.getByRole('button', { name: 'Читать полностью' }))
    expect(screen.getByRole('button', { name: 'Свернуть' })).toBeInTheDocument()

    const nextCard: Card = { ...CARD, app_id: 999, title: 'Следующая игра' }
    rerender(<CardView card={nextCard} position={2} busy={false} onAnswer={onAnswer} onPlay={onPlay} />)

    const articleAfter = container.querySelector('article')
    expect(articleAfter).toBe(articleBefore)
    expect(screen.getByRole('heading', { name: 'Следующая игра' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Читать полностью' })).toBeInTheDocument()
  })
})
