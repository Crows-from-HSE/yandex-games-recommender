import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError, connectApi, type Api } from '../api/client'
import type { Answer, Card, Explanation, LaunchSource, Mode, NextCard, Profile, Session } from '../api/types'
import { sessionStore } from './storage'

export type StandView = 'boot' | 'onboarding' | 'genres' | 'feed'

export type StandError = { message: string; retry: () => void }

type Current = { position: number; card: Card }

function errorMessage(error: unknown): string {
  if (error instanceof ApiError) return error.message
  return 'Нет связи с сервером'
}

/**
 * Состояние стенда: сессия на сервере, текущая карточка, профиль и объяснение.
 * Панель обновляется из ответов /next, /answers и /results — без лишних запросов.
 */
export function useStand() {
  const [api, setApi] = useState<Api | null>(null)
  const [mock, setMock] = useState(false)
  const [view, setView] = useState<StandView>('boot')
  const [session, setSession] = useState<Session | null>(null)
  const [current, setCurrent] = useState<Current | null>(null)
  const [exhausted, setExhausted] = useState(false)
  const [explanation, setExplanation] = useState<Explanation | null>(null)
  const [profile, setProfile] = useState<Profile | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<StandError | null>(null)
  const cards = useRef(new Map<number, Card>())
  const booted = useRef(false)

  const remember = useCallback((card: Card) => cards.current.set(card.app_id, card), [])

  const applyNext = useCallback(
    (next: NextCard | undefined) => {
      if (!next) return
      if (next.profile) setProfile(next.profile)
      if (next.exhausted || !next.card || next.position === undefined) {
        setExhausted(true)
        setCurrent(null)
        return
      }
      setExhausted(false)
      setCurrent({ position: next.position, card: next.card })
      setExplanation(next.explanation ?? null)
      remember(next.card)
    },
    [remember],
  )

  /** Запрос с индикатором; при ошибке «Повторить» запускает ту же задачу ещё раз. */
  const run = useCallback(async (task: () => Promise<void>) => {
    const attempt = async (): Promise<void> => {
      setBusy(true)
      setError(null)
      try {
        await task()
      } catch (e) {
        setError({ message: errorMessage(e), retry: () => void attempt() })
      } finally {
        setBusy(false)
      }
    }
    await attempt()
  }, [])

  const openSession = useCallback(
    async (client: Api, created: Session) => {
      setSession(created)
      applyNext(await client.next(created.session_id))
      setView('feed')
    },
    [applyNext],
  )

  // Старт: бэкенд или мок, затем восстановление сессии из localStorage (GET /api/sessions/{id}).
  useEffect(() => {
    if (booted.current) return
    booted.current = true
    let connection: { api: Api; mock: boolean } | null = null
    const attempt = async (): Promise<void> => {
      setError(null)
      try {
        connection ??= await connectApi()
        setApi(connection.api)
        setMock(connection.mock)
        const saved = sessionStore.get()
        if (!saved) return setView('onboarding')
        try {
          const state = await connection.api.sessionState(saved)
          state.shown.forEach(({ card }) => remember(card))
          await openSession(connection.api, state.session)
        } catch (e) {
          if (e instanceof ApiError && e.status === 404) {
            sessionStore.clear() // сессии больше нет на сервере — начинаем заново
            return setView('onboarding')
          }
          throw e
        }
      } catch (e) {
        setError({ message: errorMessage(e), retry: () => void attempt() })
      }
    }
    void attempt()
  }, [openSession, remember])

  const start = useCallback(
    (genres: string[], mode?: Mode) => {
      if (!api) return
      const task = async () => {
        const created = await api.createSession(genres, mode)
        sessionStore.set(created.session_id)
        setProfile(null)
        setExplanation(null)
        await openSession(api, created)
      }
      void run(task)
    },
    [api, openSession, run],
  )

  const answer = useCallback(
    (kind: Answer) => {
      if (!api || !session || !current || busy) return
      const task = async () => {
        const result = await api.answer(session.session_id, { app_id: current.card.app_id, answer: kind, next: true })
        setProfile(result.profile)
        applyNext(result.next)
      }
      void run(task)
    },
    [api, session, current, busy, run, applyNext],
  )

  /** Результат игры. Для текущей карточки он же — ответ на неё, и сразу приходит следующая. */
  const rate = useCallback(
    async (appId: number, liked: boolean, playedSeconds: number): Promise<boolean> => {
      if (!api || !session) return false
      let ok = false
      const task = async () => {
        try {
          const created = await api.result(session.session_id, {
            app_id: appId,
            liked,
            played_seconds: Math.min(Math.max(Math.round(playedSeconds), 0), 86400),
          })
          setProfile(created.profile)
        } catch (e) {
          // 404/405 — бэкенд ещё без POST /results (#37): для текущей карточки ответ всё равно запишем
          const missing = e instanceof ApiError && (e.status === 404 || e.status === 405)
          if (!missing || current?.card.app_id !== appId) throw e
        }
        if (current?.card.app_id === appId) {
          const result = await api.answer(session.session_id, {
            app_id: appId,
            answer: liked ? 'interesting' : 'not_interesting',
            next: true,
          })
          setProfile(result.profile)
          applyNext(result.next)
        }
        ok = true
      }
      await run(task)
      return ok
    },
    [api, session, current, run, applyNext],
  )

  const restart = useCallback(() => {
    sessionStore.clear()
    setSession(null)
    setCurrent(null)
    setExplanation(null)
    setProfile(null)
    setExhausted(false)
    setError(null)
    setView('onboarding')
  }, [])

  /**
   * Полный сброс профиля (ТЗ): сессия удаляется на сервере вместе с ответами, понравившимися и результатами,
   * её вклад в живой тест пропадает, стенд начинает с онбординга.
   */
  const reset = useCallback(() => {
    const current = session
    if (!api || !current) return restart()
    const task = async () => {
      try {
        await api.deleteSession(current.session_id)
      } catch (e) {
        if (!(e instanceof ApiError && e.status === 404)) throw e // уже удалена — ничего страшного
      }
      restart()
    }
    void run(task)
  }, [api, session, restart, run])

  /**
   * Смена жанров без сброса (ТЗ): ответы, понравившиеся и результаты остаются; карточку без ответа
   * сервер подбирает заново уже с новыми жанрами.
   */
  const changeGenres = useCallback(
    (genres: string[]) => {
      if (!api || !session) return
      const task = async () => {
        const updated = await api.changeGenres(session.session_id, genres)
        setSession(updated)
        setExplanation(null)
        applyNext(await api.next(updated.session_id))
        setView('feed')
      }
      void run(task)
    },
    [api, session, run, applyNext],
  )

  const editGenres = useCallback(() => {
    if (session) setView('genres')
  }, [session])

  const cancelGenres = useCallback(() => setView(session ? 'feed' : 'onboarding'), [session])

  /** Переход в игру — в журнал. Не мешает игре: если запись не удалась, игра всё равно открывается. */
  const launch = useCallback(
    (appId: number, source: LaunchSource) => {
      if (!api || !session) return
      api.launch(session.session_id, appId, source).catch(() => undefined)
    },
    [api, session],
  )

  /** Переключатель «Наша модель / Популярное»: новая сессия с теми же жанрами и ручным режимом. */
  const switchMode = useCallback((mode: Mode) => start(session?.genres ?? [], mode), [start, session])

  const cardFor = useCallback(
    async (appId: number): Promise<Card | null> => {
      const cached = cards.current.get(appId)
      if (cached) return cached
      if (!api) return null
      try {
        const card = await api.game(appId)
        remember(card)
        return card
      } catch {
        return null
      }
    },
    [api, remember],
  )

  return {
    api,
    mock,
    view,
    session,
    current,
    exhausted,
    explanation,
    profile,
    busy,
    error,
    dismissError: useCallback(() => setError(null), []),
    start,
    answer,
    rate,
    restart,
    reset,
    switchMode,
    changeGenres,
    editGenres,
    cancelGenres,
    launch,
    cardFor,
  }
}

export type Stand = ReturnType<typeof useStand>
