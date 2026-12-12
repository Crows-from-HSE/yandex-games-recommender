import { useCallback, useEffect, useState } from 'react'

export type Route = 'feed' | 'liked' | 'stats' | 'journal'

export function parseRoute(hash: string): Route {
  const path = hash.replace(/^#\/?/, '')
  return path === 'liked' || path === 'stats' || path === 'journal' ? path : 'feed'
}

/** Экраны по адресу: #/ — лента, #/liked — понравившиеся, #/stats — живой тест, #/journal — журнал сессии. */
export function useHashRoute(): [Route, (route: Route) => void] {
  const [route, setRoute] = useState(() => parseRoute(window.location.hash))
  useEffect(() => {
    const onHash = () => setRoute(parseRoute(window.location.hash))
    window.addEventListener('hashchange', onHash)
    return () => window.removeEventListener('hashchange', onHash)
  }, [])
  const go = useCallback((next: Route) => {
    window.location.hash = next === 'feed' ? '/' : `/${next}`
  }, [])
  return [route, go]
}

/** Режим «для жюри» (сырой вектор профиля) — в адресе ?jury=1, чтобы открыть его ссылкой. */
export function useJuryMode(): [boolean, (on: boolean) => void] {
  const [jury, setJury] = useState(() => new URLSearchParams(window.location.search).has('jury'))
  const toggle = useCallback((on: boolean) => {
    const url = new URL(window.location.href)
    if (on) url.searchParams.set('jury', '1')
    else url.searchParams.delete('jury')
    window.history.replaceState(null, '', url)
    setJury(on)
  }, [])
  return [jury, toggle]
}
