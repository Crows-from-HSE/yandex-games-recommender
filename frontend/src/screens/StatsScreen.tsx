import { useEffect, useState } from 'react'
import type { Api } from '../api/client'
import type { Health, Stats } from '../api/types'
import { MODE, formatDuration, formatNumber, formatPercent } from '../ui/labels'
import './screens.css'

/** Живой тест (#37): наша модель против популярного — GET /api/stats, и какая модель загружена — GET /health. */
export function StatsScreen({ api }: { api: Api }) {
  const [stats, setStats] = useState<Stats | null>(null)
  const [health, setHealth] = useState<Health | null>(null)
  const [failed, setFailed] = useState(false)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let alive = true
    Promise.all([api.stats(), api.health()])
      .then(([s, h]) => {
        if (!alive) return
        setStats(s)
        setHealth(h)
        setFailed(false)
      })
      .catch(() => alive && setFailed(true))
    return () => {
      alive = false
    }
  }, [api, attempt])

  if (failed) {
    return (
      <div className="notice" role="alert">
        <p>Не удалось загрузить сводку.</p>
        <button type="button" className="btn" onClick={() => setAttempt((n) => n + 1)}>
          Повторить
        </button>
      </div>
    )
  }
  if (!stats) {
    return (
      <div className="empty-state">
        <div className="spinner" />
      </div>
    )
  }

  const rows: { label: string; value: (m: Stats['modes'][number]) => string }[] = [
    { label: 'Сессий', value: (m) => formatNumber(m.sessions) },
    { label: 'Показано карточек', value: (m) => formatNumber(m.cards) },
    { label: 'Доля «интересно»', value: (m) => formatPercent(m.interesting_share) },
    { label: 'Сыграно игр с результатом', value: (m) => formatNumber(m.results) },
    { label: 'Доля «понравилось»', value: (m) => formatPercent(m.liked_share) },
    { label: 'Медиана времени в игре', value: (m) => formatDuration(m.median_played_seconds) },
  ]

  return (
    <section className="stats">
      <h1>Живой тест</h1>
      <p className="muted">
        Каждой новой сессии сервер случайно назначает режим: наша модель или популярное. Сессии с режимом, выбранным
        вручную, в сравнение не входят.
      </p>
      <table className="stats__table">
        <thead>
          <tr>
            <th scope="col" />
            {stats.modes.map((m) => (
              <th key={m.mode} scope="col">
                {MODE[m.mode]}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.label}>
              <th scope="row">{row.label}</th>
              {stats.modes.map((m) => (
                <td key={m.mode}>{row.value(m)}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      <p className="muted small">Обновлено {new Date(stats.updated_at).toLocaleString('ru-RU')}</p>

      {health && (
        <p className="muted small">
          Модель от {new Date(health.model.built_at).toLocaleDateString('ru-RU')}: {formatNumber(health.model.games)} игр, реранкер{' '}
          {health.model.ranker ? 'включён' : 'выключен'}, SASRec {health.model.sequence ? 'включён' : 'выключен'}, версия артефактов{' '}
          {health.model.artifacts_version}.
        </p>
      )}
    </section>
  )
}
