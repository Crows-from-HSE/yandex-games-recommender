import { useEffect, useRef, useState, type PointerEvent } from 'react'
import type { Answer, Card } from '../../api/types'
import { Cover } from '../../ui/Cover'
import { ArrowLeftIcon, ArrowRightIcon, PlayIcon } from '../../ui/Icons'
import { formatNumber } from '../../ui/labels'
import './CardView.css'

type Props = {
  card: Card
  position: number
  busy: boolean
  onAnswer: (answer: Answer) => void
  onPlay: () => void
}

const SWIPE_PX = 90

/** Карточка игры: «Неинтересно» / «Играть» / «Интересно», клавиши ← и →, свайп на телефоне. */
export function CardView({ card, position, busy, onAnswer, onPlay }: Props) {
  const [expandedAppId, setExpandedAppId] = useState<number | null>(null)
  const [drag, setDrag] = useState(0)
  const start = useRef<{ x: number; id: number } | null>(null)
  const expanded = expandedAppId === card.app_id

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement
      if (event.metaKey || event.ctrlKey || event.altKey || target.closest('input, textarea, canvas, [contenteditable]')) return
      if (event.key === 'ArrowLeft') onAnswer('not_interesting')
      else if (event.key === 'ArrowRight') onAnswer('interesting')
      else return
      event.preventDefault()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onAnswer])

  const onPointerDown = (event: PointerEvent<HTMLElement>) => {
    if (event.pointerType === 'mouse' || (event.target as HTMLElement).closest('button, a')) return
    start.current = { x: event.clientX, id: event.pointerId }
  }
  const onPointerMove = (event: PointerEvent<HTMLElement>) => {
    if (start.current?.id === event.pointerId) setDrag(event.clientX - start.current.x)
  }
  const onPointerEnd = () => {
    if (!start.current) return
    if (drag > SWIPE_PX) onAnswer('interesting')
    else if (drag < -SWIPE_PX) onAnswer('not_interesting')
    start.current = null
    setDrag(0)
  }

  const hint = drag > SWIPE_PX / 2 ? 'yes' : drag < -SWIPE_PX / 2 ? 'no' : ''

  return (
    <article
      className={`game-card-view ${hint ? `game-card-view--${hint}` : ''}`}
      style={drag ? { transform: `translateX(${drag}px) rotate(${drag / 40}deg)` } : undefined}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerEnd}
      onPointerCancel={onPointerEnd}
      aria-busy={busy}
    >
      <div className="game-card-view__cover">
        <Cover src={card.image} alt="" eager />
        <span className="game-card-view__position">Карточка {position}</span>
      </div>

      <div className="game-card-view__body">
        <h2>{card.title}</h2>
        <div className="game-card-view__meta">
          {card.genres.map((genre) => (
            <span key={genre} className="pill">
              {genre}
            </span>
          ))}
          {card.rating != null && (
            <span className="game-card-view__rating" title={`${card.rating_count ?? 0} оценок`}>
              ★ {formatNumber(card.rating)}
              {card.rating_count ? <small> · {formatNumber(card.rating_count)}</small> : null}
            </span>
          )}
        </div>
        {card.description && (
          <>
            <p className={expanded ? 'game-card-view__text' : 'game-card-view__text game-card-view__text--clamped'}>{card.description}</p>
            <button
              type="button"
              className="link-button"
              onClick={() => setExpandedAppId((id) => (id === card.app_id ? null : card.app_id))}
            >
              {expanded ? 'Свернуть' : 'Читать полностью'}
            </button>
          </>
        )}
      </div>

      <div className="game-card-view__actions">
        <button type="button" className="btn btn--no" disabled={busy} onClick={() => onAnswer('not_interesting')}>
          <span className="game-card-view__icon">
            <ArrowLeftIcon size={17} />
          </span>
          <span>Неинтересно</span>
        </button>
        <button type="button" className="btn btn--primary game-card-view__play" disabled={busy} onClick={onPlay}>
          <PlayIcon size={16} />
          <span>Играть</span>
        </button>
        <button type="button" className="btn btn--yes" disabled={busy} onClick={() => onAnswer('interesting')}>
          <span>Интересно</span>
          <span className="game-card-view__icon">
            <ArrowRightIcon size={17} />
          </span>
        </button>
      </div>
    </article>
  )
}
