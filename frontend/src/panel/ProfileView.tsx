import type { Profile } from '../api/types'
import { STAGE, formatNumber, formatSigned } from '../ui/labels'
import './panel.css'

const TOP_GENRES = 8

/** Профиль в векторах понятными срезами: стадия, счётчики, близость к жанрам, слова вкуса, ближайшие игры. */
export function ProfileView({ profile }: { profile: Profile }) {
  const genres = profile.genres.slice(0, TOP_GENRES)
  return (
    <div className="profile">
      <div className="profile__stage">
        <span className="pill pill--accent">выдача {STAGE[profile.stage]}</span>
        <span className="profile__counts">
          <b>{profile.liked_count}</b> интересно · <b>{profile.disliked_count}</b> неинтересно · <b>{profile.shown_count}</b> показано
        </span>
      </div>

      <h4>Близость к жанрам</h4>
      <ul className="affinity">
        {genres.map((genre) => {
          const width = Math.abs(genre.affinity) * 50
          return (
            <li key={genre.name}>
              <span className="affinity__title">{genre.title}</span>
              <span className="affinity__bar" aria-hidden="true">
                <span
                  className={genre.affinity >= 0 ? 'affinity__fill affinity__fill--up' : 'affinity__fill affinity__fill--down'}
                  style={genre.affinity >= 0 ? { left: '50%', width: `${width}%` } : { right: '50%', width: `${width}%` }}
                />
              </span>
              <span className="affinity__value">{formatSigned(genre.affinity)}</span>
            </li>
          )
        })}
      </ul>

      {profile.keywords && profile.keywords.length > 0 && (
        <>
          <h4>Слова вкуса</h4>
          <p className="keywords">
            {profile.keywords.map((k) => (
              <span key={k.word} className="keyword" style={{ fontSize: `${12 + Math.min(k.weight, 1) * 10}px` }}>
                {k.word}
              </span>
            ))}
          </p>
        </>
      )}

      {profile.closest_games.length > 0 && (
        <>
          <h4>Что модель считает вашим</h4>
          <ol className="closest">
            {profile.closest_games.map((game) => (
              <li key={game.app_id}>
                <span>{game.title}</span>
                <span className="muted">{formatNumber(game.similarity)}</span>
              </li>
            ))}
          </ol>
        </>
      )}
    </div>
  )
}
