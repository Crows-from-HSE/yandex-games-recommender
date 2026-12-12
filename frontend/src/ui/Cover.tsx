import { useEffect, useState } from 'react'
import type { Card } from '../api/types'
import './Cover.css'

type Props = { src: string | null | undefined; alt?: string; className?: string; eager?: boolean }

const YANDEX_COVERS = 'https://avatars.mds.yandex.net/'

// Обложки через прокси /covers: в разработке всегда, в сборке — с VITE_COVER_PROXY=1 (локальный запуск с VPN:
// прокси vite preview забирает их мимо VPN). На стенде браузер берёт их с Яндекса напрямую.
const COVER_PROXY = import.meta.env.DEV || import.meta.env.VITE_COVER_PROXY === '1'

export function coverSrc(src: string | null | undefined): string | null {
  if (!src) return null
  return COVER_PROXY && src.startsWith(YANDEX_COVERS) ? `/covers/${src.slice(YANDEX_COVERS.length)}` : src
}

/** Обложка игры с заглушкой, если картинки нет или она не загрузилась. */
export function Cover({ src: original, alt = '', className = '', eager = false }: Props) {
  const src = coverSrc(original)
  const [failedSrc, setFailedSrc] = useState<string | null>(null)
  if (!src || failedSrc === src) return <div className={`cover cover--empty ${className}`} aria-hidden="true" />
  return <img key={src} className={`cover ${className}`} src={src} alt={alt} loading={eager ? undefined : 'lazy'} onError={() => setFailedSrc(src)} />
}

/** Мини-обложка по app_id: карточка из кеша стенда или GET /api/games/{app_id}. */
export function MiniCover({ appId, title, cardFor }: { appId: number; title: string; cardFor: (id: number) => Promise<Card | null> }) {
  const [card, setCard] = useState<Card | null>(null)
  useEffect(() => {
    let alive = true
    void cardFor(appId).then((c) => alive && setCard(c))
    return () => {
      alive = false
    }
  }, [appId, cardFor])
  return <Cover src={card?.image} alt={title} className="cover--mini" />
}
