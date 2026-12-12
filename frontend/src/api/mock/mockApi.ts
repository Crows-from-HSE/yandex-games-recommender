// Мок-API по контракту docs/openapi.yaml — пока нет бэкенда (#36).
// Отвечает как сервер: те же пути, коды и схемы (это проверяет mockApi.test.ts по самому контракту).
// Игры, обложки, карта и соседи — настоящие (scripts/mock_fixture.py), а «модель» — простая:
// профиль — точка на карте, выбор — похожесть на понравившиеся, популярность и оценки.
import type {
  Answer,
  Basis,
  Card,
  Explanation,
  GameMap,
  Genre,
  JournalEvent,
  LaunchSource,
  Mode,
  NextCard,
  PlayResult,
  Profile,
  Session,
  SessionState,
  SimilarGame,
  Stats,
} from '../types'
import fixtureJson from './fixture.json'

type FixtureGame = Card & {
  genre_names: string[]
  popularity: number
  x: number
  y: number
  z: number
  near: [number, number][]
}

type Fixture = {
  version: string
  games_total: number
  genres: Genre[]
  genre_titles: Record<string, string>
  games: FixtureGame[]
  map: [number, number, number, number, string][]
}

type Impression = { position: number; app_id: number; answer: Answer | null; explanation: Explanation }

type MockSession = Session & { shown: Impression[]; results: PlayResult[]; log?: JournalEvent[] }

type Db = { sessions: Record<string, MockSession>; resultId: number; launchId?: number }

type Storage = { load(): Db | null; save(db: Db): void }

const fixture = fixtureJson as unknown as Fixture
const games = new Map(fixture.games.map((g) => [g.app_id, g]))
const STORAGE_KEY = 'ygr.mock-db'
const CANDIDATES = 300
const SIMILAR_FROM = 0.4

const STOP_WORDS = new Set(
  'чтобы которые который которая можно будет игрок игрока игроки игры игру игре играть здесь сможешь можете сможете станет поможет всегда другие других уровни уровней уровень своих своей свой очень всего этого этой этот более каждый каждого время новые новых только сможете нужно также всех будут вашего вашей ваша'.split(
    ' ',
  ),
)

const browserStorage: Storage = {
  load() {
    try {
      const raw = localStorage.getItem(STORAGE_KEY)
      return raw ? (JSON.parse(raw) as Db) : null
    } catch {
      return null
    }
  },
  save(db) {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(db))
    } catch {
      // приватный режим — живём в памяти
    }
  },
}

const memoryStorage = (): Storage => {
  let saved: Db | null = null
  return { load: () => saved, save: (db) => (saved = structuredClone(db)) }
}

class HttpError extends Error {
  readonly status: number
  readonly code: string
  constructor(status: number, code: string, message: string) {
    super(message)
    this.status = status
    this.code = code
  }
}

const json = (status: number, body: unknown, headers: Record<string, string> = {}) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json', ...headers } })

const round = (x: number, digits = 3) => Math.round(x * 10 ** digits) / 10 ** digits
const clamp = (x: number, lo = -1, hi = 1) => Math.min(Math.max(x, lo), hi)

function toCard(g: FixtureGame): Card {
  return {
    app_id: g.app_id,
    title: g.title,
    description: g.description,
    genres: g.genres,
    image: g.image,
    play_url: g.play_url,
    developer_id: g.developer_id,
    rating: g.rating,
    rating_count: g.rating_count,
  }
}

function similarity(a: FixtureGame, b: FixtureGame): number {
  const listed = a.near.find(([id]) => id === b.app_id) ?? b.near.find(([id]) => id === a.app_id)
  if (listed) return listed[1]
  return round(clamp(0.35 - Math.hypot(a.x - b.x, a.y - b.y, a.z - b.z) / 2), 3) // далеко на карте — непохожи
}

/** Что игрок думает об играх: результат игры перекрывает ответ на карточку. */
function signals(s: MockSession) {
  const result = new Map(s.results.map((r) => [r.app_id, r.liked]))
  const liked: FixtureGame[] = []
  const disliked: FixtureGame[] = []
  for (const imp of s.shown) {
    const g = games.get(imp.app_id)!
    const verdict = result.has(imp.app_id) ? result.get(imp.app_id) : imp.answer ? imp.answer === 'interesting' : null
    if (verdict === true) liked.push(g)
    if (verdict === false) disliked.push(g)
  }
  return { liked, disliked }
}

type P3 = { x: number; y: number; z: number }

const mean = (points: P3[]): P3 | null =>
  points.length
    ? {
        x: points.reduce((s, p) => s + p.x, 0) / points.length,
        y: points.reduce((s, p) => s + p.y, 0) / points.length,
        z: points.reduce((s, p) => s + p.z, 0) / points.length,
      }
    : null

function genreSeed(genres: string[]) {
  const top = fixture.games
    .filter((g) => g.genre_names.some((n) => genres.includes(n)))
    .sort((a, b) => b.popularity - a.popularity)
    .slice(0, 50)
  return mean(top)
}

function profilePoint(s: MockSession): P3 | null {
  const { liked, disliked } = signals(s)
  const seed = genreSeed(s.genres)
  const like = mean(liked)
  if (!like) return seed
  const dislike = mean(disliked)
  const k = seed ? 1.3 : 1
  const axis = (a: 'x' | 'y' | 'z') => round(clamp(((seed ? seed[a] * 0.3 : 0) + like[a] - (dislike ? 0.3 * dislike[a] : 0)) / k))
  return { x: axis('x'), y: axis('y'), z: axis('z') }
}

function keywords(liked: FixtureGame[]) {
  const counts = new Map<string, number>()
  for (const g of liked) {
    const words = new Set(g.description.toLowerCase().match(/[а-яё]{5,}/g) ?? [])
    for (const w of words) if (!STOP_WORDS.has(w)) counts.set(w, (counts.get(w) ?? 0) + 1)
  }
  const top = [...counts.entries()].sort((a, b) => b[1] - a[1]).slice(0, 8)
  const total = top.reduce((s, [, c]) => s + c, 0) || 1
  return top.map(([word, c]) => ({ word, weight: round(c / total, 2) }))
}

function buildProfile(s: MockSession, withVector: boolean): Profile {
  const { liked, disliked } = signals(s)
  const stage: Profile['stage'] = liked.length ? 'personal' : s.genres.length ? 'genres' : 'popular'
  const point = profilePoint(s)
  const shownIds = new Set(s.shown.map((imp) => imp.app_id))
  const answered = liked.length + disliked.length

  const genres = fixture.genres
    .map((g) => {
      const l = liked.filter((x) => x.genre_names.includes(g.name)).length
      const d = disliked.filter((x) => x.genre_names.includes(g.name)).length
      const chosen = s.genres.includes(g.name) ? 0.35 : 0
      return { name: g.name, title: g.title, affinity: round(clamp(((l - d) / (answered + 1)) * 1.6 + chosen), 2), liked: l, disliked: d }
    })
    .sort((a, b) => b.affinity - a.affinity)

  const closest: SimilarGame[] = point
    ? fixture.games
        .filter((g) => !shownIds.has(g.app_id))
        .map((g) => ({ g, d: Math.hypot(g.x - point.x, g.y - point.y, g.z - point.z) }))
        .sort((a, b) => a.d - b.d)
        .slice(0, 6)
        .map(({ g, d }) => ({ app_id: g.app_id, title: g.title, similarity: round(clamp(1 - d), 2), via: 'hybrid' as const }))
    : []

  const profile: Profile = {
    stage,
    liked_count: liked.length,
    disliked_count: disliked.length,
    shown_count: s.shown.length,
    genres,
    keywords: keywords(liked),
    closest_games: closest,
    map: {
      profile: stage === 'popular' ? null : point,
      liked: liked.map((g) => ({ app_id: g.app_id, title: g.title, x: g.x, y: g.y, z: g.z })),
      disliked: disliked.map((g) => ({ app_id: g.app_id, title: g.title, x: g.x, y: g.y, z: g.z })),
    },
  }
  if (withVector) profile.vector = pseudoVector(s, point)
  return profile
}

/** Сырой вектор в моке — детерминированный шум вокруг точки профиля: только чтобы было что рисовать. */
function pseudoVector(s: MockSession, point: P3 | null) {
  let seed = [...s.session_id].reduce((h, c) => (h * 31 + c.charCodeAt(0)) >>> 0, 7) + s.shown.length
  const rand = () => ((seed = (seed * 1664525 + 1013904223) >>> 0) / 2 ** 32) * 2 - 1
  const px = point?.x ?? 0
  const py = point?.y ?? 0
  const part = (n: number, scale: number) =>
    Array.from({ length: n }, (_, i) => round((Math.sin(i * 0.37 + px * 3) * px + Math.cos(i * 0.21 + py * 2) * py) * scale + rand() * 0.04, 4))
  const content = part(256, 0.12)
  const cf = part(128, 0.16)
  const norm = round(Math.sqrt([...content, ...cf].reduce((sum, v) => sum + v * v, 0)), 3)
  return { content, cf, norm }
}

type Scored = { g: FixtureGame; final: number; parts: Record<string, number>; formula: number; seq: number | null }

function score(s: MockSession): Scored[] {
  const shownIds = new Set(s.shown.map((imp) => imp.app_id))
  const { liked, disliked } = signals(s)
  const point = profilePoint(s)
  const last = s.shown.slice(-2).map((imp) => games.get(imp.app_id)!)
  const lastLiked = liked.at(-1)
  const personal = s.mode === 'personal'
  const rotate = s.genres.length && !liked.length ? s.genres[s.shown.length % s.genres.length] : null

  return fixture.games
    .filter((g) => !shownIds.has(g.app_id))
    .map((g) => {
      const popularity = g.popularity * 2
      const genre = rotate ? (g.genre_names.includes(rotate) ? 3 : 0) : s.genres.some((n) => g.genre_names.includes(n)) ? 0.3 : 0
      const near = point ? 1 - Math.hypot(g.x - point.x, g.y - point.y, g.z - point.z) : 0
      const likeMax = liked.length ? Math.max(...liked.map((l) => similarity(g, l))) : 0
      const dislikeMax = disliked.length ? Math.max(...disliked.map((d) => similarity(g, d))) : 0
      const seq = personal && lastLiked ? similarity(g, lastLiked) : null
      const quality = g.rating ? (g.rating - 4) * 0.5 : 0
      const diversity = last.some((x) => x.developer_id && x.developer_id === g.developer_id) ? -0.6 : 0
      const parts: Record<string, number> = personal
        ? {
            liked: liked.length ? likeMax * 1.6 + near * 0.4 : 0,
            sequence: seq !== null && seq > 0.45 ? (seq - 0.45) * 3 : 0,
            disliked: -dislikeMax * 0.8,
            genres: genre,
            game: popularity,
            quality,
            session: diversity,
          }
        : { genres: genre, game: popularity }
      const formula = near * 0.5 + popularity + genre
      const final = Object.values(parts).reduce((a, b) => a + b, 0)
      return { g, final, parts, formula, seq }
    })
    .sort((a, b) => b.final - a.final)
}

const BASIS_FROM_GROUP: Record<string, Basis> = { liked: 'preferences', sequence: 'history', quality: 'quality' }

function explain(s: MockSession, ranked: Scored[], position: number): Explanation {
  const top = ranked[0]
  const { g, parts } = top
  const { liked } = signals(s)
  const similar = liked
    .map((l) => ({ app_id: l.app_id, title: l.title, similarity: similarity(g, l), via: 'hybrid' as const }))
    .filter((x) => x.similarity >= SIMILAR_FROM)
    .sort((a, b) => b.similarity - a.similarity)
    .slice(0, 3)

  let basis: Basis
  if (!liked.length) basis = s.genres.length ? 'genres' : 'popular'
  else if (s.mode === 'base') basis = 'popular'
  else {
    const group = (['liked', 'sequence', 'quality'] as const).reduce((best, k) => ((parts[k] ?? 0) > (parts[best] ?? 0) ? k : best))
    basis = BASIS_FROM_GROUP[group]
  }

  const rotate = s.genres[(position - 1) % Math.max(s.genres.length, 1)]
  const lastLiked = liked.at(-1)
  const summary: Record<Basis, string> = {
    preferences: similar[0] ? `Похожа на понравившуюся «${similar[0].title}»` : 'Лежит рядом с вашим профилем',
    history: `После «${lastLiked?.title ?? ''}» игроки часто идут в эту игру`,
    genres: `Из выбранного жанра «${fixture.genre_titles[rotate] ?? rotate}»`,
    popular: s.mode === 'base' ? 'Популярное: режим без нашей модели' : 'Одна из самых популярных игр',
    quality: `Высокие оценки игроков: ${String(g.rating ?? '').replace('.', ',')} ★`,
  }

  const reasons: Explanation['reasons'] =
    s.mode === 'base'
      ? []
      : (
          [
            ['cf_like_max', 'макс. похожесть на «интересно» (истории игроков)', 'liked', (parts.liked ?? 0) * 0.6],
            ['content_like_mean', 'средняя похожесть на «интересно» (описание)', 'liked', (parts.liked ?? 0) * 0.4],
            ['sasrec_score', 'оценка SASRec: что играют после понравившихся', 'sequence', parts.sequence ?? 0],
            ['dislike_max', 'похожесть на «неинтересно»', 'disliked', parts.disliked ?? 0],
            ['genre_match', 'совпадение с выбранными жанрами', 'genres', parts.genres ?? 0],
            ['log_popularity', 'популярность игры', 'game', parts.game ?? 0],
            ['quality_bayes', 'качество по оценкам', 'game', parts.quality ?? 0],
            ['same_developer_recent', 'тот же разработчик недавно', 'session', parts.session ?? 0],
          ] as const
        )
          .map(([feature, title, group, contribution]) => ({ feature, title, group, contribution: round(contribution) }))
          .filter((r) => r.contribution !== 0)
          .sort((a, b) => Math.abs(b.contribution) - Math.abs(a.contribution))
          .slice(0, 6)

  const formulaRank = [...ranked].sort((a, b) => b.formula - a.formula).findIndex((x) => x.g === g) + 1
  return {
    app_id: g.app_id,
    title: g.title,
    position,
    basis,
    summary: summary[basis],
    similar_to: similar,
    sequence:
      s.mode === 'personal' && liked.length
        ? { input: liked.slice(-5).map((l) => ({ app_id: l.app_id, title: l.title })), rank: Math.max(1, Math.round((1 - (top.seq ?? 0)) * 120)) }
        : null,
    scores: {
      formula: round(top.formula),
      formula_rank: formulaRank,
      sequence: top.seq === null ? null : round(top.seq),
      candidate_rank: Math.min(formulaRank, 1 + Math.round(formulaRank / 3)),
      candidates: Math.min(CANDIDATES, ranked.length),
      ranker: s.mode === 'personal' ? round(top.final - (parts.quality ?? 0) - (parts.session ?? 0)) : null,
      quality_bonus: round(parts.quality ?? 0),
      diversity_penalty: round(parts.session ?? 0),
      final: round(top.final),
    },
    reasons,
    alternatives: ranked.slice(1, 4).map((x) => ({ app_id: x.g.app_id, title: x.g.title, final: round(x.final) })),
  }
}

/** Место игры в выдаче до последнего ответа — та же «модель» без него (как rank_change у сервера). */
function rankChange(s: MockSession, appId: number): Explanation['rank_change'] {
  const last = [...s.shown].reverse().find((imp) => imp.answer !== null || s.results.some((r) => r.app_id === imp.app_id))
  if (!last) return null
  const result = s.results.find((r) => r.app_id === last.app_id)
  const liked = result ? result.liked : last.answer === 'interesting'
  const previous: MockSession = {
    ...s,
    shown: s.shown.filter((imp) => imp.app_id !== last.app_id),
    results: s.results.filter((r) => r.app_id !== last.app_id),
  }
  const index = score(previous).findIndex((x) => x.g.app_id === appId)
  return {
    before: index < 0 || index >= CANDIDATES ? null : index + 1,
    after: 1,
    answer: { app_id: last.app_id, title: games.get(last.app_id)!.title, answer: liked ? 'interesting' : 'not_interesting' },
  }
}

function nextCard(s: MockSession): NextCard {
  const answered = new Set(s.results.map((r) => r.app_id))
  const pending = s.shown.at(-1)
  // повторный вызов без ответа — та же карточка
  if (pending && pending.answer === null && !answered.has(pending.app_id)) {
    return { exhausted: false, position: pending.position, card: toCard(games.get(pending.app_id)!), explanation: pending.explanation, profile: buildProfile(s, false) }
  }
  const ranked = score(s)
  if (!ranked.length) return { exhausted: true, profile: buildProfile(s, false) }
  const position = s.shown.length + 1
  const explanation = { ...explain(s, ranked, position), rank_change: rankChange(s, ranked[0].g.app_id) }
  s.shown.push({ position, app_id: ranked[0].g.app_id, answer: null, explanation })
  record(s, { kind: 'impression', position, app_id: ranked[0].g.app_id })
  return { exhausted: false, position, card: toCard(ranked[0].g), explanation, profile: buildProfile(s, false) }
}

/** Журнал по ТЗ: показы, ответы, результаты, переходы в игры и смены жанров — по времени. */
function record(s: MockSession, event: Omit<JournalEvent, 'at'>) {
  s.log ??= []
  s.log.push({ at: new Date().toISOString(), ...event })
}

function journal(s: MockSession) {
  const events = (s.log ?? []).map((e) => (e.app_id === undefined ? e : { ...e, title: games.get(e.app_id)?.title }))
  return { session_id: s.session_id, events }
}

function sessionState(s: MockSession): SessionState {
  const result = new Map(s.results.map((r) => [r.app_id, r.liked]))
  const { liked } = signals(s)
  return {
    session: publicSession(s),
    shown: s.shown.map((imp) => ({ position: imp.position, card: toCard(games.get(imp.app_id)!), answer: imp.answer, result: result.get(imp.app_id) ?? null })),
    liked: liked.map(toCard),
  }
}

function publicSession(s: MockSession): Session {
  return { session_id: s.session_id, mode: s.mode, manual_mode: s.manual_mode, genres: s.genres, created_at: s.created_at }
}

function stats(db: Db): Stats {
  const modes = (['personal', 'base'] as Mode[]).map((mode) => {
    const sessions = Object.values(db.sessions).filter((s) => s.mode === mode && !s.manual_mode)
    const answers = sessions.flatMap((s) => s.shown.filter((imp) => imp.answer))
    const results = sessions.flatMap((s) => s.results)
    const seconds = results.map((r) => r.played_seconds).filter((x): x is number => x != null).sort((a, b) => a - b)
    return {
      mode,
      sessions: sessions.length,
      cards: sessions.reduce((n, s) => n + s.shown.length, 0),
      interesting_share: answers.length ? round(answers.filter((imp) => imp.answer === 'interesting').length / answers.length) : 0,
      results: results.length,
      liked_share: results.length ? round(results.filter((r) => r.liked).length / results.length) : 0,
      median_played_seconds: seconds.length ? seconds[Math.floor(seconds.length / 2)] : null,
    }
  })
  return { modes, updated_at: new Date().toISOString() }
}

// --- проверка входа: как сервер, 422 на неверное ---

function invalid(message: string): never {
  throw new HttpError(422, 'invalid', message)
}

const isInt = (x: unknown): x is number => typeof x === 'number' && Number.isInteger(x)

function readSessionCreate(body: unknown): { genres: string[]; mode?: Mode } {
  if (typeof body !== 'object' || body === null) invalid('ожидался JSON-объект')
  const { genres = [], mode } = body as { genres?: unknown; mode?: unknown }
  if (!Array.isArray(genres) || genres.length > 10 || !genres.every((g) => typeof g === 'string')) invalid('genres — до 10 строк')
  if (mode !== undefined && mode !== 'personal' && mode !== 'base') invalid('mode — personal или base')
  return { genres: genres.filter((g) => fixture.genre_titles[g]), mode }
}

function readAnswer(body: unknown) {
  const { app_id, answer, next = true } = (body ?? {}) as Record<string, unknown>
  if (!isInt(app_id)) invalid('app_id — целое число')
  if (answer !== 'interesting' && answer !== 'not_interesting') invalid('answer — interesting или not_interesting')
  if (typeof next !== 'boolean') invalid('next — true или false')
  return { app_id, answer: answer as Answer, next }
}

function readLaunch(body: unknown): { app_id: number; source: LaunchSource } {
  const { app_id, source = 'window' } = (body ?? {}) as Record<string, unknown>
  if (!isInt(app_id)) invalid('app_id — целое число')
  if (source !== 'window' && source !== 'link') invalid('source — window или link')
  return { app_id, source }
}

function readGenres(body: unknown): string[] {
  const { genres } = (body ?? {}) as { genres?: unknown }
  if (!Array.isArray(genres) || genres.length > 10 || !genres.every((g) => typeof g === 'string')) invalid('genres — до 10 строк')
  const unknown = genres.filter((g) => !fixture.genre_titles[g])
  if (unknown.length) throw new HttpError(422, 'invalid_genre', `Неизвестные жанры: ${unknown.join(', ')}`)
  return [...new Set(genres)]
}

function readResult(body: unknown) {
  const { app_id, liked, played_seconds, note } = (body ?? {}) as Record<string, unknown>
  if (!isInt(app_id)) invalid('app_id — целое число')
  if (typeof liked !== 'boolean') invalid('liked — true или false')
  if (played_seconds !== undefined && (!isInt(played_seconds) || played_seconds < 0 || played_seconds > 86400)) invalid('played_seconds — от 0 до 86400')
  if (note !== undefined && (typeof note !== 'string' || note.length > 500)) invalid('note — строка до 500 символов')
  return { app_id, liked, played_seconds: (played_seconds as number | undefined) ?? null, note: (note as string | undefined) ?? null }
}

/**
 * fetch, который отвечает как бэкенд стенда. `storage: 'memory'` — для тестов.
 * sessionMode — как SESSION_MODE у сервера: режим сессии, если клиент его не передал (по умолчанию personal).
 */
export function createMockFetch(
  options: { storage?: 'browser' | 'memory'; random?: () => number; sessionMode?: Mode | 'random' } = {},
) {
  const storage = options.storage === 'memory' ? memoryStorage() : browserStorage
  const random = options.random ?? Math.random
  const sessionMode = options.sessionMode ?? 'personal'
  const db: Db = storage.load() ?? { sessions: {}, resultId: 0 }

  const getSession = (id: string) => {
    const s = db.sessions[id]
    if (!s) throw new HttpError(404, 'not_found', 'Нет такой сессии')
    return s
  }
  const requireShown = (s: MockSession, appId: number) => {
    const imp = s.shown.find((x) => x.app_id === appId)
    if (!imp) throw new HttpError(409, 'not_shown', `Игра ${appId} не показывалась в этой сессии`)
    return imp
  }

  async function handle(method: string, url: URL, body: unknown): Promise<Response> {
    const path = url.pathname
    let m: RegExpMatchArray | null

    if (method === 'GET' && path === '/health') {
      return json(200, { status: 'ok', model: { artifacts_version: 5, built_at: fixture.version, games: fixture.games_total, ranker: true, sequence: true }, db: 'ok' })
    }
    if (method === 'GET' && path === '/api/genres') return json(200, fixture.genres)
    if (method === 'GET' && (m = path.match(/^\/api\/games\/(\d+)$/))) {
      const g = games.get(Number(m[1]))
      if (!g) throw new HttpError(404, 'not_found', 'Нет такой игры')
      return json(200, toCard(g))
    }
    if (method === 'GET' && path === '/api/map') {
      const points: GameMap['points'] = [
        ...fixture.map.map(([app_id, x, y, z, genre]) => ({ app_id, x, y, z, genre })),
        ...fixture.games.map((g) => ({ app_id: g.app_id, x: g.x, y: g.y, z: g.z, genre: g.genre_names[0] })),
      ]
      return json(200, { version: fixture.version, points }, { ETag: `"${fixture.version}"` })
    }
    if (method === 'GET' && path === '/api/stats') return json(200, stats(db))
    if (method === 'POST' && path === '/api/sessions') {
      const { genres, mode } = readSessionCreate(body)
      const id = crypto.randomUUID()
      db.sessions[id] = {
        session_id: id,
        mode: mode ?? (sessionMode === 'random' ? (random() < 0.5 ? 'personal' : 'base') : sessionMode),
        manual_mode: mode !== undefined,
        genres,
        created_at: new Date().toISOString(),
        shown: [],
        results: [],
      }
      return json(201, publicSession(db.sessions[id]))
    }

    if (!(m = path.match(/^\/api\/sessions\/([0-9a-f-]{36})(\/.*)?$/))) throw new HttpError(404, 'not_found', 'Нет такого пути')
    const s = getSession(m[1])
    const rest = m[2] ?? ''

    if (method === 'GET' && rest === '') return json(200, sessionState(s))
    if (method === 'DELETE' && rest === '') {
      delete db.sessions[s.session_id] // полный сброс профиля: сводка пересчитывается без сессии
      return new Response(null, { status: 204 })
    }
    if (method === 'PATCH' && rest === '') {
      s.genres = readGenres(body)
      // карточку без ответа, без результата и без перехода в игру подбираем заново — уже с новыми жанрами
      const last = s.shown.at(-1)
      const launched = (appId: number) => (s.log ?? []).some((e) => e.kind === 'launch' && e.app_id === appId)
      const pending = last && !last.answer && !s.results.some((r) => r.app_id === last.app_id) && !launched(last.app_id)
      if (pending) s.shown.pop()
      record(s, pending ? { kind: 'genres', genres: s.genres, replaced_app_id: last.app_id } : { kind: 'genres', genres: s.genres })
      return json(200, publicSession(s))
    }
    if (method === 'POST' && rest === '/launches') {
      const { app_id, source } = readLaunch(body)
      requireShown(s, app_id)
      const created_at = new Date().toISOString()
      record(s, { kind: 'launch', app_id, source })
      return json(201, { id: (db.launchId = (db.launchId ?? 0) + 1), app_id, source, created_at })
    }
    if (method === 'GET' && rest === '/journal') return json(200, journal(s))
    if (method === 'POST' && rest === '/next') return json(200, nextCard(s))
    if (method === 'POST' && rest === '/answers') {
      const { app_id, answer, next } = readAnswer(body)
      requireShown(s, app_id).answer = answer
      record(s, { kind: 'answer', app_id, answer })
      return json(200, next ? { profile: buildProfile(s, false), next: nextCard(s) } : { profile: buildProfile(s, false) })
    }
    if (method === 'POST' && rest === '/results') {
      const input = readResult(body)
      const imp = requireShown(s, input.app_id)
      s.results = s.results.filter((r) => r.app_id !== input.app_id)
      const result: PlayResult = { id: ++db.resultId, session_id: s.session_id, ...input, mode: s.mode, position: imp.position, created_at: new Date().toISOString() }
      s.results.push(result)
      record(s, { kind: 'result', app_id: input.app_id, liked: input.liked, played_seconds: input.played_seconds })
      return json(201, { result, profile: buildProfile(s, false) })
    }
    if (method === 'GET' && rest === '/results') return json(200, s.results)
    if (method === 'GET' && rest === '/profile') return json(200, buildProfile(s, (url.searchParams.get('include') ?? '').split(',').includes('vector')))
    if (method === 'GET' && rest === '/explanations/latest') {
      const last = s.shown.at(-1)
      if (!last) throw new HttpError(404, 'not_found', 'Карточек ещё не было')
      return json(200, last.explanation)
    }
    if (method === 'GET' && (m = rest.match(/^\/explanations\/(\d+)$/))) {
      const imp = s.shown.find((x) => x.app_id === Number(m![1]))
      if (!imp) throw new HttpError(404, 'not_found', 'Игра не показывалась')
      return json(200, imp.explanation)
    }
    throw new HttpError(404, 'not_found', 'Нет такого пути')
  }

  return async (request: Request): Promise<Response> => {
    const url = new URL(request.url)
    let body: unknown
    if (request.method === 'POST' || request.method === 'PATCH') {
      try {
        const text = await request.text()
        body = text ? JSON.parse(text) : {}
      } catch {
        return json(422, { code: 'invalid', message: 'тело — не JSON' })
      }
    }
    try {
      const response = await handle(request.method, url, body)
      storage.save(db)
      return response
    } catch (error) {
      if (error instanceof HttpError) return json(error.status, { code: error.code, message: error.message })
      throw error
    }
  }
}
