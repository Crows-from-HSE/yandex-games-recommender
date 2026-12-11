// Несколько реальных игр из каталога (artifacts/games.json) — для макета, пока нет ленты от API.
export type DemoGame = { appId: number; title: string; genres: string[]; image: string }

const cover = (path: string) => `https://avatars.mds.yandex.net/get-games/${path}/pjpg464x261`

export const DEMO_GAMES: DemoGame[] = [
  { appId: 222031, title: 'Разбери Кубик', genres: ['головоломки'], image: cover('1892995/2a000001871307116c101631c2bf23043799') },
  { appId: 99195, title: 'Слова из слова', genres: ['головоломки'], image: cover('1881371/2a000001902b801d0534f85fe1876b8593e7') },
  { appId: 96447, title: 'Пасьянс «Паук»', genres: ['карты'], image: cover('12797757/2a0000018f38cb8d22f81401e4781f14b7ee') },
  { appId: 263344, title: 'Red Ball 4', genres: ['аркады'], image: cover('1881957/2a0000018b28464d76bafecc1d3c73224a7f') },
  { appId: 288720, title: 'Битва суперкаров 3D', genres: ['аркады', '3D'], image: cover('11385414/2a0000018d6530b20c984e8b962260096fe0') },
  { appId: 272081, title: 'М5 Асфальт 8: Дикие шашки', genres: ['гонки'], image: cover('3006389/2a00000193186819d891bc5900d6a74e6882') },
]
