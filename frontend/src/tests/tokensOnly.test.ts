// @vitest-environment node
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join, relative, resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

function collectFiles(dir: string): string[] {
  const files: string[] = []
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry)
    if (statSync(full).isDirectory()) {
      files.push(...collectFiles(full))
    } else if (entry.endsWith('.css') || entry.endsWith('.tsx')) {
      files.push(full)
    }
  }
  return files
}

const HEX_COLOR = /#[0-9a-fA-F]{3,8}\b/g

describe('Design tokens enforcement', () => {
  const srcRoot = resolve(__dirname, '..')
  const files = collectFiles(srcRoot)

  it('has no hardcoded hex colors in .css or .tsx files outside styles/tokens.css', () => {
    const violations: string[] = []

    for (const file of files) {
      const rel = relative(srcRoot, file).replace(/\\/g, '/')
      if (rel === 'styles/tokens.css' || rel.startsWith('tests/') || rel.endsWith('.test.tsx')) continue

      const content = readFileSync(file, 'utf-8')
      const matches = content.match(HEX_COLOR)
      if (matches) {
        violations.push(`${rel}: ${matches.join(', ')}`)
      }
    }

    expect(violations).toEqual([])
  })
})
