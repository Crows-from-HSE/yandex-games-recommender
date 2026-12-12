import { useRef } from 'react'
import type { Mode } from '../api/types'
import { MODE } from '../ui/labels'
import type { Route } from './routing'
import type { Stand } from './useStand'

type Props = {
  stand: Stand
  route: Route
  go: (route: Route) => void
  jury: boolean
  setJury: (on: boolean) => void
}

export function Header({ stand, route, go, jury, setJury }: Props) {
  const menu = useRef<HTMLDetailsElement>(null)
  const close = () => menu.current?.removeAttribute('open')
  const liked = stand.profile?.liked_count ?? 0

  const askReset = () => {
    close()
    if (window.confirm('Сбросить профиль? Ответы, понравившиеся и результаты игр удалятся, статистика обнулится.')) {
      go('feed')
      stand.reset()
    }
  }

  const pickMode = (mode: Mode) => {
    close()
    go('feed')
    stand.switchMode(mode)
  }

  return (
    <header className="stand__header">
      <button type="button" className="stand__brand" onClick={() => go('feed')}>
        Во что сыграть дальше?
      </button>

      <nav className="stand__nav" aria-label="Разделы">
        <a href="#/" aria-current={route === 'feed' ? 'page' : undefined}>
          Игры
        </a>
        <a href="#/liked" aria-current={route === 'liked' ? 'page' : undefined}>
          Понравившиеся{liked ? <span className="stand__count">{liked}</span> : null}
        </a>
        <a href="#/stats" aria-current={route === 'stats' ? 'page' : undefined}>
          Живой тест
        </a>
      </nav>

      {stand.mock && (
        <span className="pill pill--warn stand__mock" title="Бэкенд не ответил — фронтенд отвечает сам себе по контракту docs/openapi.yaml на настоящих играх">
          мок-данные
        </span>
      )}

      {stand.session && (
        <button type="button" className="stand__reset" onClick={askReset} title="Сбросить профиль и статистику">
          <span aria-hidden="true">↺</span> <span className="stand__reset-text">Сбросить</span>
        </button>
      )}

      <details className="menu" ref={menu}>
        <summary aria-label="Меню">⋯</summary>
        <div className="menu__list">
          <p className="menu__label">Режим выдачи</p>
          {(['personal', 'base'] as Mode[]).map((mode) => (
            <button
              key={mode}
              type="button"
              role="menuitemradio"
              aria-checked={stand.session?.mode === mode}
              disabled={!stand.session}
              onClick={() => pickMode(mode)}
            >
              {stand.session?.mode === mode ? '● ' : '○ '}
              {MODE[mode]}
            </button>
          ))}
          <p className="menu__hint">Новая сессия с теми же жанрами. Режим, выбранный вручную, в живой тест не идёт.</p>
          <hr />
          <label className="menu__check">
            <input type="checkbox" checked={jury} onChange={(event) => setJury(event.target.checked)} /> Режим для жюри: сырой вектор
          </label>
          <hr />
          <button type="button" onClick={askReset}>
            Сбросить профиль и статистику
          </button>
        </div>
      </details>
    </header>
  )
}
