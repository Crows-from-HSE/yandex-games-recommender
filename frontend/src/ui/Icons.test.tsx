import { render } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { ArrowLeftIcon, ArrowRightIcon, CloseIcon, ExternalLinkIcon, MoonIcon, PlayIcon, ReloadIcon, SunIcon } from './Icons'

describe('Icons', () => {
  it('renders decorative SVG icons with aria-hidden="true"', () => {
    const { container } = render(
      <div>
        <ArrowLeftIcon />
        <ArrowRightIcon />
        <ReloadIcon />
        <ExternalLinkIcon />
        <PlayIcon />
        <CloseIcon />
        <SunIcon />
        <MoonIcon />
      </div>,
    )
    const svgs = container.querySelectorAll('svg')
    expect(svgs).toHaveLength(8)
    for (const svg of svgs) {
      expect(svg).toHaveAttribute('aria-hidden', 'true')
    }
  })
})
