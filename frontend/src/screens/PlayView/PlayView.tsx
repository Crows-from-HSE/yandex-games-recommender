import type { Card } from '../../api/types'
import { GameWindow } from '../../game-window/GameWindow'
import './PlayView.css'

type Props = {
  card: Card
  onClose: () => void
  onRate: (liked: boolean, playedSeconds: number) => void
  onExternal?: () => void
}

/** Игра в окне стенда. Ответ «понравилась?» под окном — результат игры (POST /results). */
export function PlayView({ card, onClose, onRate, onExternal }: Props) {
  return (
    <section className="play-view" aria-label={`Игра «${card.title}»`}>
      <GameWindow
        appId={card.app_id}
        title={card.title}
        onClose={onClose}
        onExternal={onExternal}
        onRate={(r) => onRate(r.liked, r.played_seconds)}
      />
    </section>
  )
}
