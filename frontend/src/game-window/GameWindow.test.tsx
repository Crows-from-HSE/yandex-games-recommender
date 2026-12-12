import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { expectNoA11yViolations } from '../tests/testA11y'
import { GameWindow } from './GameWindow'

describe('GameWindow', () => {
  it('renders centered toolbar controls and forwards close and rating', async () => {
    const onClose = vi.fn()
    const onRate = vi.fn()
    const { container } = render(<GameWindow appId={272081} title="Разбери Кубик" onClose={onClose} onRate={onRate} />)

    expect(screen.getByText('Разбери Кубик')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Назад' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Обновить' })).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: /К карточке/i }))
    expect(onClose).toHaveBeenCalledTimes(1)

    fireEvent.click(screen.getByRole('button', { name: 'Нет' }))
    expect(onRate).toHaveBeenCalledWith({ app_id: 272081, liked: false, played_seconds: expect.any(Number) })
    expect(screen.getByText('Записали: не понравилась')).toBeInTheDocument()
    await expectNoA11yViolations(container)
  })
})
