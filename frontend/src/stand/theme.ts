export type Theme = 'light' | 'dark'

const THEME_KEY = 'stand.theme.v1'

/** Читает сохранённую тему; по умолчанию для демо-стенда используется светлая. */
export function getInitialTheme(): Theme {
  try {
    const saved = window.localStorage.getItem(THEME_KEY)
    if (saved === 'light' || saved === 'dark') return saved
  } catch {
    // localStorage может быть недоступен в приватном режиме
  }
  return 'light'
}

/** Применяет тему к корневому элементу и сохраняет выбор пользователя. */
export function applyTheme(theme: Theme): void {
  document.documentElement.dataset.theme = theme
  try {
    window.localStorage.setItem(THEME_KEY, theme)
  } catch {
    // игнорируем ошибку квоты/доступа
  }
}
