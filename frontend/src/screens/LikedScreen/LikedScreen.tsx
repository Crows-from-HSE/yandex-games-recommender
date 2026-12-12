import { useCallback, useEffect, useState } from 'react'
import type { Card, Explanation, PlayResult, SessionState } from '../../api/types'
import { ExplanationView } from '../../panel/ExplanationView'
import type { Stand } from '../../stand/useStand'
import { Cover } from '../../ui/Cover'
import { formatDuration } from '../../ui/labels'
import { PlayView } from '../PlayView/PlayView'
import './LikedScreen.css'

type Props = { stand: Stand }

/** «Понравившиеся» и история сессии: GET /api/sessions/{id}, GET …/results, «почему показали» по каждой карточке. */
export function LikedScreen({ stand }: Props) {
  const { api, session } = stand
  const [state, setState] = useState<SessionState | null>(null)
  const [results, setResults] = useState<PlayResult[]>([])
  const [failed, setFailed] = useState(false)
  const [playing, setPlaying] = useState<Card | null>(null)
  const [version, setVersion] = useState(0)

  useEffect(() => {
    if (!api || !session) return
    let alive = true
    // GET /results появится в бэкенде с #37 — без него экран всё равно работает
    Promise.all([api.sessionState(session.session_id), api.results(session.session_id).catch((): PlayResult[] => [])])
      .then(([s, r]) => {
        if (!alive) return
        setState(s)
        setResults(r)
        setFailed(false)
      })
      .catch(() => alive && setFailed(true))
    return () => {
      alive = false
    }
  }, [api, session, version])

  const refresh = useCallback(() => setVersion((n) => n + 1), [])

  if (playing) {
    return (
      <PlayView
        card={playing}
        onClose={() => setPlaying(null)}
        onExternal={() => stand.launch(playing.app_id, 'link')}
        onRate={async (liked, seconds) => {
          if (await stand.rate(playing.app_id, liked, seconds)) {
            setPlaying(null)
            refresh()
          }
        }}
      />
    )
  }

  if (failed) {
    return (
      <div className="notice" role="alert">
        <p>Не удалось загрузить понравившиеся.</p>
        <button type="button" className="btn" onClick={refresh}>
          Повторить
        </button>
      </div>
    )
  }
  if (!state) {
    return (
      <div className="empty-state">
        <div className="spinner" />
      </div>
    )
  }

  const resultOf = new Map(state.shown.map((s) => [s.card.app_id, s.result]))
  const seconds = new Map(results.map((r) => [r.app_id, r.played_seconds]))

  return (
    <section className="liked">
      <h1>Понравившиеся</h1>
      {state.liked.length === 0 ? (
        <p className="muted">Здесь появятся игры, на которые вы ответили «интересно» или которые понравились после игры.</p>
      ) : (
        <ul className="liked__grid">
          {state.liked.map((card) => (
            <li key={card.app_id} className="liked__item">
              <Cover src={card.image} alt="" />
              <div className="liked__body">
                <h3>{card.title}</h3>
                <p className="muted">{card.genres.join(' · ')}</p>
                {resultOf.get(card.app_id) === true && (
                  <span className="pill pill--accent">понравилась после игры · {formatDuration(seconds.get(card.app_id))}</span>
                )}
              </div>
              <button
                type="button"
                className="btn btn--primary"
                onClick={() => {
                  stand.launch(card.app_id, 'window')
                  setPlaying(card)
                }}
              >
                ▶ Играть
              </button>
            </li>
          ))}
        </ul>
      )}

      <h2>Все карточки сессии</h2>
      <ol className="history">
        {state.shown.map((item) => (
          <HistoryRow key={item.position} stand={stand} item={item} />
        ))}
      </ol>
    </section>
  )
}

function HistoryRow({ stand, item }: { stand: Stand; item: SessionState['shown'][number] }) {
  const [open, setOpen] = useState(false)
  const [explanation, setExplanation] = useState<Explanation | null>(null)

  const toggle = async () => {
    setOpen((x) => !x)
    if (explanation || !stand.api || !stand.session) return
    try {
      setExplanation(await stand.api.explanation(stand.session.session_id, item.card.app_id))
    } catch {
      setOpen(false)
    }
  }

  const answer = item.answer === 'interesting' ? 'интересно' : item.answer === 'not_interesting' ? 'неинтересно' : 'без ответа'
  const answerClass = item.answer === 'interesting' ? 'pill--yes' : item.answer === 'not_interesting' ? 'pill--no' : ''
  return (
    <li className="history__row">
      <div className="history__line">
        <span className="history__position">{item.position}</span>
        <span className="history__title">{item.card.title}</span>
        <span className={`pill ${answerClass}`}>{answer}</span>
        {item.result != null && (
          <span className={`pill ${item.result ? 'pill--yes' : 'pill--no'}`}>
            {item.result ? 'понравилась после игры' : 'не понравилась после игры'}
          </span>
        )}
        <button type="button" className="link-button" aria-expanded={open} onClick={toggle}>
          {open ? 'Скрыть' : 'Почему показали?'}
        </button>
      </div>
      {open && explanation && (
        <div className="history__why">
          <ExplanationView explanation={explanation} cardFor={stand.cardFor} compact />
        </div>
      )}
    </li>
  )
}
