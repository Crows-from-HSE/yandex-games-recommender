import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import type { Stand } from '../stand/useStand'
import { expectNoA11yViolations } from '../tests/testA11y'
import { Header } from './Header'

function makeStand(): Stand {
  return {
    mock: true,
    session: { session_id: 's1', mode: 'personal', manual_mode: false, selected_genres: [] },
    profile: { liked_count: 2 },
    switchMode: vi.fn(),
    restart: vi.fn(),
  } as unknown as Stand
}

describe('Header', () => {
  it('renders nav, large jury checkbox, and theme toggle', async () => {
    const setJury = vi.fn()
    const onToggleTheme = vi.fn()
    const go = vi.fn()
    const { container } = render(
      <Header stand={makeStand()} route="feed" go={go} jury={false} setJury={setJury} theme="light" onToggleTheme={onToggleTheme} />,
    )

    expect(screen.getByRole('link', { name: 'Игры' })).toHaveAttribute('aria-current', 'page')
    expect(screen.getByText('мок-данные')).toBeInTheDocument()

    const checkbox = screen.getByRole('checkbox', { name: 'Режим для жюри' })
    fireEvent.click(checkbox)
    expect(setJury).toHaveBeenCalledWith(true)

    const themeSwitch = screen.getByRole('switch', { name: 'Переключить на тёмную тему' })
    expect(themeSwitch).toHaveAttribute('aria-checked', 'false')
    fireEvent.click(themeSwitch)
    expect(onToggleTheme).toHaveBeenCalledTimes(1)
    await expectNoA11yViolations(container)
  })
})
