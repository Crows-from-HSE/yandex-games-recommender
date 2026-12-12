import { useEffect, useState } from 'react'
import { ApiError, type Api } from '../../api/client'
import type { Health, Stats } from '../../api/types'
import { MODE, formatDuration, formatNumber, formatPercent } from '../../ui/labels'
import './StatsScreen.css'

/** Живой тест (#37): наша модель против популярного — GET /api/stats, и какая модель загружена — GET /health. */
export function StatsScreen({ api }: { api: Api }) {
  const [stats, setStats] = useState<Stats | null>(null)
  const [health, setHealth] = useState<Health | null>(null)
  const [failed, setFailed] = useState(false)
  const [missing, setMissing] = useState(false)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let alive = true
    api.health().then((h) => alive && setHealth(h), () => undefined)
    api
      .stats()
      .then((s) => {
        if (!alive) return
        setStats(s)
        setFailed(false)
      })
      .catch((e: unknown) => {
        if (!alive) return
        // 404 — бэкенд ещё без /api/stats (#37), это не сбой сети
        if (e instanceof ApiError && e.status === 404) setMissing(true)
        else setFailed(true)
      })
    return () => {
      alive = false
    }
  }, [api, attempt])

  if (missing) {
    return (
      <section className="stats">
        <h1>Живой тест</h1>
        <p className="muted">Сервер пока не отдаёт сводку живого теста — она появится вместе с /api/stats.</p>
      </section>
    )
  }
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
        Сравнение моделей на живых сессиях. По умолчанию все сессии — наша модель; живой тест 50/50 «наша модель
        против популярного» включается на сервере настройкой SESSION_MODE=random. Сессии с режимом, выбранным вручную в
        меню, в сравнение не входят.
      </p>
      <table className="stats__table">
        <thead>
          <tr>
            <th scope="col">Показатель</th>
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
        <>
          <h2 className="stats__subtitle">Текущая модель</h2>
          <table className="stats__table stats__table--kv">
            <thead>
              <tr>
                <th scope="col">Параметр</th>
                <th scope="col">Значение</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <th scope="row">Дата сборки</th>
                <td>{new Date(health.model.built_at).toLocaleDateString('ru-RU')}</td>
              </tr>
              <tr>
                <th scope="row">Игр в каталоге</th>
                <td>{formatNumber(health.model.games)}</td>
              </tr>
              <tr>
                <th scope="row">Реранкер</th>
                <td>{health.model.ranker ? 'Включён' : 'Выключен'}</td>
              </tr>
              <tr>
                <th scope="row">SASRec</th>
                <td>{health.model.sequence ? 'Включён' : 'Выключен'}</td>
              </tr>
              <tr>
                <th scope="row">Версия артефактов</th>
                <td>{health.model.artifacts_version}</td>
              </tr>
            </tbody>
          </table>
        </>
      )}
    </section>
  )
}
