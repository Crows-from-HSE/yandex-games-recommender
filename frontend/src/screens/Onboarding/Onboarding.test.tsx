import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import type { Api } from '../../api/client'
import { expectNoA11yViolations } from '../../tests/testA11y'
import { Onboarding } from './Onboarding'

function makeApi(): Api {
  return {
    genres: vi.fn().mockResolvedValue([
      { name: 'puzzles', title: 'Головоломки', games_count: 120 },
      { name: 'race', title: 'Гонки', games_count: 80 },
    ]),
  } as unknown as Api
}

describe('Onboarding', () => {
  it('loads genres, toggles selection, and starts session', async () => {
    const onStart = vi.fn()
    const { container } = render(<Onboarding api={makeApi()} busy={false} onStart={onStart} />)

    const puzzleBtn = await screen.findByRole('button', { name: /Головоломки/ })
    fireEvent.click(puzzleBtn)
    expect(puzzleBtn).toHaveAttribute('aria-pressed', 'true')

    fireEvent.click(screen.getByRole('button', { name: 'Начать: 1 из 10' }))
    expect(onStart).toHaveBeenCalledWith(['puzzles'])

    fireEvent.click(screen.getByRole('button', { name: 'Пропустить — начать с популярного' }))
    expect(onStart).toHaveBeenCalledWith([])

    await waitFor(() => expect(container.querySelectorAll('.genre').length).toBe(2))
    await expectNoA11yViolations(container)
  })
})
