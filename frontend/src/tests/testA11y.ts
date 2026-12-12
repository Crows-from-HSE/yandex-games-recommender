import axe from 'axe-core'
import { expect } from 'vitest'

/**
 * Проверяет DOM-контейнер на соответствие WCAG 2.0 AA через axe-core.
 * Отключаем `color-contrast`, так как happy-dom не вычисляет реальные CSS-цвета —
 * контраст всех токенов и ::selection проверяется математически в `theme.wcag.test.ts`.
 */
export async function expectNoA11yViolations(container: HTMLElement): Promise<void> {
  const result = await axe.run(container, {
    runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa'] },
    rules: {
      'color-contrast': { enabled: false },
    },
  })
  const summary = result.violations.map((v) => `${v.id}: ${v.help} (${v.nodes.length})`).join('; ')
  expect(result.violations, summary).toEqual([])
}
