// @vitest-environment node
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

const TOKENS_CSS = readFileSync(resolve(__dirname, '../styles/tokens.css'), 'utf-8')
const INDEX_CSS = readFileSync(resolve(__dirname, '../index.css'), 'utf-8')

type Rgb = [number, number, number]

function parseHex(hex: string): Rgb {
  const clean = hex.trim().replace(/^#/, '')
  if (clean.length === 3) {
    return [
      Number.parseInt(clean[0] + clean[0], 16),
      Number.parseInt(clean[1] + clean[1], 16),
      Number.parseInt(clean[2] + clean[2], 16),
    ]
  }
  if (clean.length === 6) {
    return [
      Number.parseInt(clean.slice(0, 2), 16),
      Number.parseInt(clean.slice(2, 4), 16),
      Number.parseInt(clean.slice(4, 6), 16),
    ]
  }
  throw new Error(`Unsupported color token: ${hex}`)
}

function relativeLuminance([r, g, b]: Rgb): number {
  const linear = [r, g, b].map((channel) => {
    const s = channel / 255
    return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4
  })
  return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]
}

function contrastRatio(fgHex: string, bgHex: string): number {
  const l1 = relativeLuminance(parseHex(fgHex))
  const l2 = relativeLuminance(parseHex(bgHex))
  const lighter = Math.max(l1, l2)
  const darker = Math.min(l1, l2)
  return (lighter + 0.05) / (darker + 0.05)
}

function extractVars(blockHeader: string): Record<string, string> {
  const start = TOKENS_CSS.indexOf(blockHeader)
  if (start === -1) throw new Error(`Missing block: ${blockHeader}`)
  const open = TOKENS_CSS.indexOf('{', start)
  const close = TOKENS_CSS.indexOf('}', open)
  const body = TOKENS_CSS.slice(open + 1, close)
  const vars: Record<string, string> = {}
  for (const match of body.matchAll(/(--[a-z0-9-]+)\s*:\s*([^;]+);/gi)) {
    vars[match[1]] = match[2].trim()
  }
  return vars
}

describe('WCAG 2.0 AA contrast & ::selection', () => {
  const light = extractVars(':root,\n[data-theme=\'light\']')
  const dark = extractVars('[data-theme=\'dark\']')

  it('defines ::selection and ::-moz-selection using theme tokens', () => {
    expect(INDEX_CSS).toMatch(/::selection\s*\{[^}]*background:\s*var\(--selection-bg\)[^}]*color:\s*var\(--selection-text\)/s)
    expect(INDEX_CSS).toMatch(/::-moz-selection\s*\{[^}]*background:\s*var\(--selection-bg\)[^}]*color:\s*var\(--selection-text\)/s)
  })

  for (const [name, vars] of [
    ['light', light],
    ['dark', dark],
  ] as const) {
    describe(`${name} theme`, () => {
      it('meets WCAG 2.0 AA (>= 4.5:1) for all normal text/background pairs', () => {
        const textPairs: Array<[string, string, string]> = [
          ['text on bg', '--text', '--bg'],
          ['text on surface', '--text', '--surface'],
          ['text on surface-2', '--text', '--surface-2'],
          ['muted on bg', '--muted', '--bg'],
          ['muted on surface', '--muted', '--surface'],
          ['muted on surface-2', '--muted', '--surface-2'],
          ['accent-text on bg', '--accent-text', '--bg'],
          ['accent-text on surface', '--accent-text', '--surface'],
          ['accent-text on accent-soft', '--accent-text', '--accent-soft'],
          ['accent-on on accent', '--accent-on', '--accent'],
          ['accent-on on accent-strong', '--accent-on', '--accent-strong'],
          ['yes-text on yes', '--yes-text', '--yes'],
          ['no-text on no-bg', '--no-text', '--no-bg'],
          ['yes on surface-2', '--yes', '--surface-2'],
          ['no on surface-2', '--no', '--surface-2'],
          ['warn on surface', '--warn', '--surface'],
          ['warn on warn-soft', '--warn', '--warn-soft'],
          ['badge-text on badge-bg', '--badge-text', '--badge-bg'],
          ['basis-text on basis-history', '--basis-text', '--basis-history'],
          ['basis-text on basis-preferences', '--basis-text', '--basis-preferences'],
          ['basis-text on basis-genres', '--basis-text', '--basis-genres'],
          ['basis-text on basis-quality', '--basis-text', '--basis-quality'],
          ['basis-popular-text on basis-popular-bg', '--basis-popular-text', '--basis-popular-bg'],
          ['game-overlay-text on game-stage-bg', '--game-overlay-text', '--game-stage-bg'],
          ['game-overlay-link on game-stage-bg', '--game-overlay-link', '--game-stage-bg'],
        ]
        for (const [label, fg, bg] of textPairs) {
          const ratio = contrastRatio(vars[fg], vars[bg])
          expect(ratio, `${name} ${label} (${vars[fg]} vs ${vars[bg]})`).toBeGreaterThanOrEqual(4.5)
        }
      })

      it('meets WCAG 2.0 AA (>= 3.0:1) for UI control borders and map profile dot', () => {
        expect(contrastRatio(vars['--control-border'], vars['--surface'])).toBeGreaterThanOrEqual(3.0)
        expect(contrastRatio(vars['--accent'], vars['--surface'])).toBeGreaterThanOrEqual(3.0)
        expect(contrastRatio(vars['--map-profile'], vars['--map-bg'])).toBeGreaterThanOrEqual(4.5)
      })

      it('meets WCAG 2.0 AA (>= 4.5:1) for ::selection text and stays distinct from every background', () => {
        const selContrast = contrastRatio(vars['--selection-text'], vars['--selection-bg'])
        expect(selContrast, `${name} ::selection text vs background`).toBeGreaterThanOrEqual(4.5)

        // Выделение должно быть визуально отличимо от фонов (не белое на белом и не сливаться с поверхностью)
        for (const surfaceKey of ['--bg', '--surface', '--surface-2']) {
          const diff = contrastRatio(vars['--selection-bg'], vars[surfaceKey])
          expect(diff, `${name} --selection-bg vs ${surfaceKey}`).toBeGreaterThanOrEqual(2.5)
        }
      })
    })
  }
})
