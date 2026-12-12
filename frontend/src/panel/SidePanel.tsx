import { useEffect, useState } from 'react'
import type { GameMap, Genre, Profile } from '../api/types'
import type { Stand } from '../stand/useStand'
import { MODE } from '../ui/labels'
import { ExplanationView } from './ExplanationView'
import { GameMap3D } from './GameMap3D'
import { ProfileView } from './ProfileView'
import { VectorStrip } from './VectorStrip'
import './panel.css'

type Props = { stand: Stand; jury: boolean }

/**
 * Боковая панель (#42): почему показана карточка, профиль в векторах и карта игр.
 * Профиль и объяснение приходят в ответах /next, /answers, /results; карта — один раз.
 * На телефоне — лист, выезжающий снизу.
 */
export function SidePanel({ stand, jury }: Props) {
  const { api, session, profile, explanation } = stand
  const [map, setMap] = useState<GameMap | null>(null)
  const [mapMissing, setMapMissing] = useState(false)
  const [genres, setGenres] = useState<Genre[]>([])
  const [vector, setVector] = useState<Profile['vector'] | null>(null)
  const [open, setOpen] = useState(false)

  useEffect(() => {
    if (!api) return
    let alive = true
    api.map().then((m) => alive && setMap(m), () => alive && setMapMissing(true))
    api.genres().then((g) => alive && setGenres(g), () => undefined)
    return () => {
      alive = false
    }
  }, [api])

  // Сырой вектор — только в режиме для жюри: GET /profile?include=vector после каждого изменения профиля.
  useEffect(() => {
    if (!jury || !api || !session || !profile) return
    let alive = true
    api.profile(session.session_id, true).then((p) => alive && setVector(p.vector ?? null), () => undefined)
    return () => {
      alive = false
    }
  }, [jury, api, session, profile])

  return (
    <aside className={open ? 'side-panel side-panel--open' : 'side-panel'} aria-label="Как модель видит вас">
      <button type="button" className="side-panel__handle" aria-expanded={open} onClick={() => setOpen((x) => !x)}>
        <span className="side-panel__grip" aria-hidden="true" />
        {open ? 'Скрыть' : 'Почему эта игра · профиль'}
      </button>

      <div className="side-panel__scroll">
        <header className="side-panel__header">
          <h2>Как модель видит вас</h2>
          {session && (
            <span className={session.mode === 'personal' ? 'pill pill--accent' : 'pill pill--warn'} title={session.manual_mode ? 'режим выбран вручную' : 'режим назначен случайно — живой тест'}>
              {MODE[session.mode]}
              {session.manual_mode ? '' : ' · случайно'}
            </span>
          )}
        </header>

        <section className="side-panel__section">
          <h3>Почему эта игра</h3>
          {explanation ? (
            <ExplanationView explanation={explanation} cardFor={stand.cardFor} />
          ) : (
            <p className="muted">
              {stand.current ? 'Сервер пока не присылает объяснение выбора.' : 'Объяснение появится вместе с первой карточкой.'}
            </p>
          )}
        </section>

        <section className="side-panel__section">
          <h3>Профиль</h3>
          {profile ? <ProfileView profile={profile} /> : <p className="muted">Профиль строится по ответам.</p>}
        </section>

        <section className="side-panel__section">
          <h3>Карта игр</h3>
          <p className="muted small">
            Похожие игры лежат рядом. Белая точка — ваш вкус: она сдвигается после каждого ответа. Карту можно вращать
            мышью или пальцем, двойной клик — исходный вид.
          </p>
          {map ? (
            <GameMap3D map={map} profile={profile} genres={genres} />
          ) : mapMissing ? (
            <p className="muted small">Сервер пока не отдаёт карту игр.</p>
          ) : (
            <div className="game-map__placeholder" />
          )}
        </section>

        {jury && (
          <section className="side-panel__section">
            <h3>Сырой вектор профиля</h3>
            {vector ? <VectorStrip vector={vector} /> : <p className="muted small">Загружаем…</p>}
          </section>
        )}
      </div>
    </aside>
  )
}
