import { useEffect, useState } from 'react'
import { SidePanel } from './panel/SidePanel'
import { CardView } from './screens/CardView/CardView'
import { JournalScreen } from './screens/JournalScreen/JournalScreen'
import { LikedScreen } from './screens/LikedScreen/LikedScreen'
import { Onboarding } from './screens/Onboarding/Onboarding'
import { PlayView } from './screens/PlayView/PlayView'
import { StatsScreen } from './screens/StatsScreen/StatsScreen'
import { Header } from './stand/Header'
import { useHashRoute, useJuryMode } from './stand/routing'
import { applyTheme, getInitialTheme, type Theme } from './stand/theme'
import { useStand, type Stand } from './stand/useStand'
import './ui/ui.css'
import './App.css'

export default function App() {
  const stand = useStand()
  const [route, go] = useHashRoute()
  const [jury, setJury] = useJuryMode()
  const [theme, setTheme] = useState<Theme>(getInitialTheme)

  useEffect(() => {
    applyTheme(theme)
  }, [theme])

  if (stand.view === 'boot' || !stand.api) {
    return (
      <div className="boot">
        {stand.error ? (
          <div className="notice" role="alert">
            <p>{stand.error.message}</p>
            <button type="button" className="btn" onClick={stand.error.retry}>
              Повторить
            </button>
          </div>
        ) : (
          <div className="spinner" aria-label="Загрузка" />
        )}
      </div>
    )
  }

  let content
  if (route === 'stats') content = <StatsScreen api={stand.api} />
  else if (route === 'liked' && stand.session) content = <LikedScreen key={stand.session.session_id} stand={stand} />
  else if (route === 'journal' && stand.session)
    content = <JournalScreen key={stand.session.session_id} api={stand.api} sessionId={stand.session.session_id} />
  else if (stand.view === 'onboarding') content = <Onboarding api={stand.api} busy={stand.busy} onStart={(genres) => stand.start(genres)} />
  else if (stand.view === 'genres' && stand.session)
    content = (
      <Onboarding
        api={stand.api}
        busy={stand.busy}
        initial={stand.session.genres}
        onStart={stand.changeGenres}
        onCancel={stand.cancelGenres}
      />
    )
  else content = <Feed stand={stand} jury={jury} />

  return (
    <div className="stand">
      <Header
        stand={stand}
        route={route}
        go={go}
        jury={jury}
        setJury={setJury}
        theme={theme}
        onToggleTheme={() => setTheme((t) => (t === 'light' ? 'dark' : 'light'))}
      />
      {stand.error && (
        <div className="notice stand__error" role="alert">
          <p>{stand.error.message}</p>
          <button type="button" className="btn" onClick={stand.error.retry}>
            Повторить
          </button>
          <button type="button" className="btn btn--ghost" onClick={stand.dismissError} aria-label="Скрыть">
            ×
          </button>
        </div>
      )}
      <main className="stand__main">{content}</main>
    </div>
  )
}

/** Лента: карточка (или окно игры) слева, панель справа. */
function Feed({ stand, jury }: { stand: Stand; jury: boolean }) {
  // Окно открыто для конкретной игры: пришла следующая карточка — окно само закрывается.
  const [playingAppId, setPlayingAppId] = useState<number | null>(null)
  const { current } = stand
  const playing = current !== null && playingAppId === current.card.app_id

  let main
  if (stand.exhausted) {
    main = (
      <div className="empty-state">
        <h2>Игры закончились</h2>
        <p>Вы посмотрели всё, что модель смогла подобрать в этой сессии.</p>
        <button type="button" className="btn btn--primary" onClick={stand.reset}>
          Начать заново
        </button>
      </div>
    )
  } else if (!current) {
    main = (
      <div className="empty-state">
        <div className="spinner" aria-label="Загрузка" />
      </div>
    )
  } else if (playing) {
    main = (
      <PlayView
        card={current.card}
        onClose={() => setPlayingAppId(null)}
        onExternal={() => stand.launch(current.card.app_id, 'link')}
        onRate={(liked, seconds) => void stand.rate(current.card.app_id, liked, seconds)}
      />
    )
  } else {
    main = (
      <CardView
        card={current.card}
        position={current.position}
        busy={stand.busy}
        onAnswer={stand.answer}
        onPlay={() => {
          stand.launch(current.card.app_id, 'window')
          setPlayingAppId(current.card.app_id)
        }}
      />
    )
  }

  return (
    <div className={playing ? 'feed feed--playing' : 'feed'}>
      <div className="feed__main">{main}</div>
      <SidePanel stand={stand} jury={jury} />
    </div>
  )
}
