import { useState } from 'react'
import { DEMO_GAMES } from './demoGames'
import { GameWindow, type PlayRating } from './game-window/GameWindow'
import { yandexGameUrl } from './game-window/protocol'
import './App.css'

type RatedGame = PlayRating & { title: string }

// Макет: выбор игры, окно Яндекс Игр и оценки. Позже оценки уйдут в POST /api/sessions/{id}/results.
export default function App() {
  const [appId, setAppId] = useState(DEMO_GAMES[0].appId)
  const [ratings, setRatings] = useState<RatedGame[]>([])
  const selected = DEMO_GAMES.find((game) => game.appId === appId)

  const onRate = (rating: PlayRating) => {
    const title = DEMO_GAMES.find((game) => game.appId === rating.app_id)?.title ?? `Игра ${rating.app_id}`
    setRatings((list) => [{ ...rating, title }, ...list.filter((item) => item.app_id !== rating.app_id)])
  }

  return (
    <div className="app">
      <header className="app__header">
        <h1>Во что сыграть дальше?</h1>
        <span className="app__badge">макет окна игры</span>
      </header>

      <aside className="app__games" aria-label="Игры">
        <h2>Игры</h2>
        <ul>
          {DEMO_GAMES.map((game) => (
            <li key={game.appId}>
              <button
                type="button"
                className={game.appId === appId ? 'game-card game-card--active' : 'game-card'}
                aria-pressed={game.appId === appId}
                onClick={() => setAppId(game.appId)}
              >
                <img src={game.image} alt="" loading="lazy" />
                <span className="game-card__title">{game.title}</span>
                <span className="game-card__genres">{game.genres.join(' · ')}</span>
              </button>
            </li>
          ))}
        </ul>
      </aside>

      <main className="app__window">
        <GameWindow appId={appId} title={selected?.title} onRate={onRate} />
        <p className="app__note">
          Окно — обычная страница Яндекс Игр в браузере на нашем сервере: с рекламой Яндекса, без входа в аккаунт и без
          ваших кук. Мы только показываем картинку и передаём клики. Звук пока не передаётся.
        </p>
      </main>

      <aside className="app__ratings" aria-label="Оценки">
        <h2>Оценки</h2>
        {ratings.length === 0 ? (
          <p className="app__empty">Сыграйте и ответьте «понравилась?» под окном — оценка появится здесь.</p>
        ) : (
          <ul>
            {ratings.map((item) => (
              <li key={item.app_id} className={item.liked ? 'rating rating--liked' : 'rating'}>
                <span className="rating__mark">{item.liked ? '♥' : '✕'}</span>
                <a href={yandexGameUrl(item.app_id)} target="_blank" rel="noopener noreferrer">
                  {item.title}
                </a>
                <span className="rating__time">{formatSeconds(item.played_seconds)}</span>
              </li>
            ))}
          </ul>
        )}
      </aside>
    </div>
  )
}

function formatSeconds(seconds: number): string {
  if (seconds < 60) return `${seconds} с`
  return `${Math.floor(seconds / 60)} мин ${seconds % 60} с`
}
