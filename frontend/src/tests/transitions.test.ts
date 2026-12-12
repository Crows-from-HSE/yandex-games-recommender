// @vitest-environment node
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

function collectCssFiles(dir: string): string[] {
  const files: string[] = []
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry)
    if (statSync(full).isDirectory()) {
      files.push(...collectCssFiles(full))
    } else if (entry.endsWith('.css')) {
      files.push(full)
    }
  }
  return files
}

const FORBIDDEN_COLOR_TRANSITION = /\b(all|color|background|background-color|border|border-color)\b/i

describe('Instant theme switching (0s color/border transitions)', () => {
  const srcRoot = resolve(__dirname, '..')
  const cssFiles = collectCssFiles(srcRoot)

  it('has no non-zero CSS transitions on color, background, or border properties', () => {
    const violations: string[] = []

    for (const file of cssFiles) {
      const content = readFileSync(file, 'utf-8')
      for (const match of content.matchAll(/transition(?:-property)?\s*:\s*([^;]+);/gi)) {
        const value = match[1].trim()
        if (value === 'none' || /\b0m?s\b/.test(value)) continue
        if (FORBIDDEN_COLOR_TRANSITION.test(value)) {
          violations.push(`${file}: "${match[0]}"`)
        }
      }
    }

    expect(violations).toEqual([])
  })
})
