import { useEffect, useState } from 'react'
import type { Api } from '../../api/client'
import type { Journal, JournalEvent } from '../../api/types'
import { formatDuration } from '../../ui/labels'
import './JournalScreen.css'

type Props = { api: Api; sessionId: string }

const time = new Intl.DateTimeFormat('ru-RU', { hour: '2-digit', minute: '2-digit', second: '2-digit' })

const KIND: Record<JournalEvent['kind'], string> = {
  impression: 'Показ',
  answer: 'Ответ',
  launch: 'Переход в игру',
  result: 'Результат игры',
  genres: 'Смена жанров',
}

function detail(event: JournalEvent, genreTitle: (name: string) => string): string {
  switch (event.kind) {
    case 'impression':
      return `карточка ${event.position}`
    case 'answer':
      return event.answer === 'interesting' ? 'интересно' : 'неинтересно'
    case 'launch':
      return event.source === 'link' ? 'ссылкой на Яндекс Игры' : 'в окне стенда'
    case 'result':
      return `${event.liked ? 'понравилась' : 'не понравилась'} · ${formatDuration(event.played_seconds)}`
    case 'genres': {
      const genres = event.genres?.length ? event.genres.map(genreTitle).join(', ') : 'без жанров'
      return event.replaced_app_id ? `${genres} · карточку без ответа подобрали заново` : genres
    }
  }
}

/** Журнал сессии по ТЗ: показы, ответы, переходы в игры, результаты и смены жанров — по времени. */
export function JournalScreen({ api, sessionId }: Props) {
  const [journal, setJournal] = useState<Journal | null>(null)
  const [titles, setTitles] = useState<Record<string, string>>({})
  const [failed, setFailed] = useState(false)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let alive = true
    api
      .journal(sessionId)
      .then((j) => alive && (setJournal(j), setFailed(false)))
      .catch(() => alive && setFailed(true))
    api
      .genres()
      .then((list) => alive && setTitles(Object.fromEntries(list.map((g) => [g.name, g.title]))))
      .catch(() => undefined) // без названий покажем name жанров
    return () => {
      alive = false
    }
  }, [api, sessionId, attempt])

  if (failed) {
    return (
      <div className="notice" role="alert">
        <p>Не удалось загрузить журнал.</p>
        <button type="button" className="btn" onClick={() => setAttempt((n) => n + 1)}>
          Повторить
        </button>
      </div>
    )
  }
  if (!journal) {
    return (
      <div className="empty-state">
        <div className="spinner" aria-label="Загрузка" />
      </div>
    )
  }

  const events = [...journal.events].reverse() // свежее сверху
  return (
    <section className="journal">
      <h1>Журнал сессии</h1>
      <p className="muted">
        Всё, что происходило в этой сессии: показы карточек, ответы, переходы в игры, результаты игр и смены жанров. Хранится на
        сервере и переживает перезагрузку; «Сбросить» удаляет его вместе с профилем.
      </p>
      {events.length === 0 ? (
        <p className="muted">Пока пусто.</p>
      ) : (
        <table className="journal__table">
          <thead>
            <tr>
              <th scope="col">Время</th>
              <th scope="col">Событие</th>
              <th scope="col">Игра</th>
              <th scope="col">Подробности</th>
            </tr>
          </thead>
          <tbody>
            {events.map((event, i) => (
              <tr key={`${event.at}-${event.kind}-${i}`} className={`journal__row journal__row--${event.kind}`}>
                <td className="journal__time">{time.format(new Date(event.at))}</td>
                <td>{KIND[event.kind]}</td>
                <td>{event.title ?? (event.app_id ? `#${event.app_id}` : '—')}</td>
                <td className="muted">{detail(event, (name) => titles[name] ?? name)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  )
}
