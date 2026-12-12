// В localStorage — только id сессии (#40): всё остальное хранит сервер.
const KEY = 'ygr.session_id'

export const sessionStore = {
  get(): string | null {
    try {
      return localStorage.getItem(KEY)
    } catch {
      return null
    }
  },
  set(id: string) {
    try {
      localStorage.setItem(KEY, id)
    } catch {
      // приватный режим: сессия живёт до перезагрузки
    }
  },
  clear() {
    try {
      localStorage.removeItem(KEY)
    } catch {
      // нечего чистить
    }
  },
}
