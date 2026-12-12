import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

vi.mock('../stand/useStand', () => ({
  useStand: () => ({
    view: 'onboarding',
    mock: false,
    api: {
      genres: vi.fn().mockResolvedValue([{ name: 'puzzles', title: 'Головоломки', count: 10 }]),
    },
    session: null,
    current: null,
    profile: null,
    explanation: null,
    busy: false,
    error: null,
    startSession: vi.fn(),
    answer: vi.fn(),
    rate: vi.fn(),
    switchMode: vi.fn(),
    restart: vi.fn(),
    cardFor: vi.fn(),
  }),
}))

import App from '../App'

describe('App', () => {
  it('applies light theme by default and renders onboarding screen', async () => {
    render(<App />)
    expect(document.documentElement.dataset.theme).toBe('light')
    expect(await screen.findByRole('button', { name: /Головоломки/ })).toBeInTheDocument()
  })
})
