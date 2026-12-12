import { useEffect, useState } from 'react'
import type { Api } from '../../api/client'
import type { Genre } from '../../api/types'
import { formatNumber } from '../../ui/labels'
import './Onboarding.css'

type Props = {
  api: Api
  busy: boolean
  onStart: (genres: string[]) => void
  /** Смена жанров в идущей сессии: выбранные сейчас жанры и «Отмена». */
  initial?: string[]
  onCancel?: () => void
}

const MAX_GENRES = 10

/** Первый экран: жанры из GET /api/genres, можно выбрать несколько или пропустить. Он же — смена жанров. */
export function Onboarding({ api, busy, onStart, initial, onCancel }: Props) {
  const editing = onCancel !== undefined
  const [genres, setGenres] = useState<Genre[] | null>(null)
  const [failed, setFailed] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const [picked, setPicked] = useState<string[]>(initial ?? [])

  useEffect(() => {
    let alive = true
    api
      .genres()
      .then((list) => alive && setGenres(list))
      .catch(() => alive && setFailed(true))
    return () => {
      alive = false
    }
  }, [api, attempt])

  const toggle = (name: string) =>
    setPicked((list) => (list.includes(name) ? list.filter((g) => g !== name) : list.length < MAX_GENRES ? [...list, name] : list))

  return (
    <section className="onboarding">
      <h1>{editing ? 'Изменить жанры' : 'Во что сыграть дальше?'}</h1>
      <p className="onboarding__lead">
        {editing
          ? 'Ответы, понравившиеся и результаты игр останутся — поменяется только стартовый вклад жанров в профиль. Текущую карточку без ответа подберём заново.'
          : 'Покажем игры по одной. Отвечайте «интересно» или «неинтересно» — подборка будет подстраиваться под вас с каждым ответом. Чтобы начать точнее, выберите жанры, которые нравятся.'}
      </p>

      {failed ? (
        <div className="notice" role="alert">
          <p>Не удалось загрузить жанры.</p>
          <button
            type="button"
            className="btn"
            onClick={() => {
              setFailed(false)
              setAttempt((n) => n + 1)
            }}
          >
            Повторить
          </button>
        </div>
      ) : !genres ? (
        <div className="empty-state">
          <div className="spinner" />
        </div>
      ) : (
        <ul className="genre-grid" aria-label="Жанры">
          {genres.map((genre) => {
            const on = picked.includes(genre.name)
            return (
              <li key={genre.name}>
                <button type="button" className={on ? 'genre genre--on' : 'genre'} aria-pressed={on} onClick={() => toggle(genre.name)}>
                  <span className="genre__title">{genre.title}</span>
                  <span className="genre__count">{formatNumber(genre.games)} игр</span>
                </button>
              </li>
            )
          })}
        </ul>
      )}

      {editing ? (
        <div className="onboarding__actions">
          <button type="button" className="btn btn--primary" disabled={busy || !genres} onClick={() => onStart(picked)}>
            {picked.length ? `Сохранить: ${picked.length} из ${MAX_GENRES}` : 'Сохранить без жанров'}
          </button>
          <button type="button" className="btn btn--ghost" disabled={busy} onClick={onCancel}>
            Отмена
          </button>
        </div>
      ) : (
        <div className="onboarding__actions">
          <button type="button" className="btn btn--primary" disabled={busy || !picked.length} onClick={() => onStart(picked)}>
            {picked.length ? `Начать: ${picked.length} из ${MAX_GENRES}` : 'Выберите жанры'}
          </button>
          <button type="button" className="btn btn--ghost" disabled={busy} onClick={() => onStart([])}>
            Пропустить — начать с популярного
          </button>
        </div>
      )}
    </section>
  )
}
