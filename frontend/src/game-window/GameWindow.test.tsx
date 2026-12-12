import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { expectNoA11yViolations } from '../tests/testA11y'
import { GameWindow } from './GameWindow'

const GAME_WINDOW_CSS = readFileSync(resolve(__dirname, './GameWindow.css'), 'utf-8')

describe('GameWindow', () => {
  it('renders centered toolbar controls and forwards close and rating', async () => {
    const onClose = vi.fn()
    const onRate = vi.fn()
    const { container } = render(<GameWindow appId={272081} title="Разбери Кубик" onClose={onClose} onRate={onRate} />)

    expect(screen.getByText('Разбери Кубик')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Назад' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Обновить' })).toBeInTheDocument()

    const noBtn = screen.getByRole('button', { name: 'Нет' })
    const yesBtn = screen.getByRole('button', { name: 'Да' })
    expect(noBtn).toHaveClass('game-window__no')
    expect(yesBtn).toHaveClass('game-window__yes')

    expect(GAME_WINDOW_CSS).toMatch(/\.game-window__rate button\s*\{[^}]*border-radius:\s*999px/s)
    expect(GAME_WINDOW_CSS).toMatch(/\.game-window__no\s*\{[^}]*background:\s*var\(--no-bg\)/s)
    expect(GAME_WINDOW_CSS).toMatch(/\.game-window__yes\s*\{[^}]*background:\s*var\(--yes\)/s)

    fireEvent.click(screen.getByRole('button', { name: /К карточке/i }))
    expect(onClose).toHaveBeenCalledTimes(1)

    fireEvent.click(noBtn)
    expect(onRate).toHaveBeenCalledWith({ app_id: 272081, liked: false, played_seconds: expect.any(Number) })
    expect(screen.getByText('Записали: не понравилась')).toBeInTheDocument()
    await expectNoA11yViolations(container)
  })
})
