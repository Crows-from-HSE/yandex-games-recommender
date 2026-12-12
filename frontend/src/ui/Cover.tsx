import { useEffect, useState } from 'react'
import type { Card } from '../api/types'
import './Cover.css'

type Props = { src: string | null | undefined; alt?: string; className?: string; eager?: boolean }

const YANDEX_COVERS = 'https://avatars.mds.yandex.net/'

/** В разработке обложки идут через прокси dev-сервера /covers (там их можно пустить мимо VPN). */
export function coverSrc(src: string | null | undefined): string | null {
  if (!src) return null
  return import.meta.env.DEV && src.startsWith(YANDEX_COVERS) ? `/covers/${src.slice(YANDEX_COVERS.length)}` : src
}

/** Обложка игры с заглушкой, если картинки нет или она не загрузилась. */
export function Cover({ src: original, alt = '', className = '', eager = false }: Props) {
  const src = coverSrc(original)
  const [failedSrc, setFailedSrc] = useState<string | null>(null)
  if (!src || failedSrc === src) return <div className={`cover cover--empty ${className}`} aria-hidden="true" />
  return <img className={`cover ${className}`} src={src} alt={alt} loading={eager ? undefined : 'lazy'} onError={() => setFailedSrc(src)} />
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
