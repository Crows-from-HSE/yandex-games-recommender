import createClient from 'openapi-fetch'
import type { paths } from './schema'
import type {
  AnswerCreate,
  AnswerResult,
  ApiErrorBody,
  Card,
  Explanation,
  GameMap,
  Genre,
  Health,
  Journal,
  Launch,
  LaunchSource,
  Mode,
  NextCard,
  PlayResult,
  PlayResultCreate,
  Profile,
  Session,
  SessionState,
  Stats,
} from './types'

/** Ошибка API в формате контракта (`Error`) или сети. */
export class ApiError extends Error {
  readonly status: number
  readonly code: string

  constructor(status: number, code: string, message: string) {
    super(message)
    this.status = status
    this.code = code
  }
}

type Result<T> = { data?: T; error?: unknown; response: Response }

function unwrap<T>({ data, error, response }: Result<T>): T {
  if (response.ok && data !== undefined) return data
  const body = (error ?? {}) as Partial<ApiErrorBody>
  throw new ApiError(response.status, body.code ?? 'http_error', body.message ?? `Сервер ответил ${response.status}`)
}

export type ResultCreated = { result: PlayResult; profile: Profile }

/** Все запросы стенда по контракту. Один и тот же код работает с бэкендом и с моком. */
export function createApi(fetchImpl?: (request: Request) => Promise<Response>, baseUrl = '') {
  const client = createClient<paths>({ baseUrl: baseUrl || window.location.origin, fetch: fetchImpl })
  const session = (id: string) => ({ path: { session_id: id } })

  return {
    health: async (): Promise<Health> => unwrap(await client.GET('/health')),
    genres: async (): Promise<Genre[]> => unwrap(await client.GET('/api/genres')),
    game: async (appId: number): Promise<Card> =>
      unwrap(await client.GET('/api/games/{app_id}', { params: { path: { app_id: appId } } })),
    map: async (): Promise<GameMap> => unwrap(await client.GET('/api/map', { cache: 'no-cache' })),
    createSession: async (genres: string[], mode?: Mode): Promise<Session> =>
      unwrap(await client.POST('/api/sessions', { body: mode ? { genres, mode } : { genres } })),
    /** Полный сброс профиля: сессия со всеми ответами и результатами (204, повторно — 404). */
    deleteSession: async (id: string): Promise<void> => {
      const { error, response } = await client.DELETE('/api/sessions/{session_id}', { params: session(id) })
      if (response.ok) return
      const body = (error ?? {}) as Partial<ApiErrorBody>
      throw new ApiError(response.status, body.code ?? 'http_error', body.message ?? `Сервер ответил ${response.status}`)
    },
    /** Смена жанров без сброса: ответы остаются, карточка без ответа подбирается заново. */
    changeGenres: async (id: string, genres: string[]): Promise<Session> =>
      unwrap(await client.PATCH('/api/sessions/{session_id}', { params: session(id), body: { genres } })),
    /** Переход в игру — в журнал: «Играть» в окне стенда или ссылка на Яндекс Игры. */
    launch: async (id: string, appId: number, source: LaunchSource): Promise<Launch> =>
      unwrap(await client.POST('/api/sessions/{session_id}/launches', { params: session(id), body: { app_id: appId, source } })),
    journal: async (id: string): Promise<Journal> =>
      unwrap(await client.GET('/api/sessions/{session_id}/journal', { params: session(id) })),
    sessionState: async (id: string): Promise<SessionState> =>
      unwrap(await client.GET('/api/sessions/{session_id}', { params: session(id) })),
    next: async (id: string): Promise<NextCard> =>
      unwrap(await client.POST('/api/sessions/{session_id}/next', { params: session(id) })),
    answer: async (id: string, body: AnswerCreate): Promise<AnswerResult> =>
      unwrap(await client.POST('/api/sessions/{session_id}/answers', { params: session(id), body })),
    result: async (id: string, body: PlayResultCreate): Promise<ResultCreated> =>
      unwrap(await client.POST('/api/sessions/{session_id}/results', { params: session(id), body })),
    results: async (id: string): Promise<PlayResult[]> =>
      unwrap(await client.GET('/api/sessions/{session_id}/results', { params: session(id) })),
    profile: async (id: string, withVector = false): Promise<Profile> =>
      unwrap(
        await client.GET('/api/sessions/{session_id}/profile', {
          params: { ...session(id), query: withVector ? { include: ['vector'] } : {} },
        }),
      ),
    latestExplanation: async (id: string): Promise<Explanation> =>
      unwrap(await client.GET('/api/sessions/{session_id}/explanations/latest', { params: session(id) })),
    explanation: async (id: string, appId: number): Promise<Explanation> =>
      unwrap(
        await client.GET('/api/sessions/{session_id}/explanations/{app_id}', {
          params: { path: { session_id: id, app_id: appId } },
        }),
      ),
    stats: async (): Promise<Stats> => unwrap(await client.GET('/api/stats')),
  }
}

export type Api = ReturnType<typeof createApi>

// auto — мок, только если бэкенд не ответил на /health (так удобно в разработке, пока нет #36).
const MOCK = (import.meta.env.VITE_API_MOCK ?? (import.meta.env.DEV ? 'auto' : 'off')) as 'auto' | 'on' | 'off'
const HEALTH_TIMEOUT_MS = 1500

async function backendAlive(): Promise<boolean> {
  try {
    const response = await fetch('/health', { signal: AbortSignal.timeout(HEALTH_TIMEOUT_MS) })
    const body = (await response.json()) as Partial<Health>
    return response.ok && body.status === 'ok'
  } catch {
    return false
  }
}

/** Клиент стенда: настоящий бэкенд или мок по контракту (`mock: true` — показать это в интерфейсе). */
export async function connectApi(): Promise<{ api: Api; mock: boolean }> {
  const mock = MOCK === 'on' || (MOCK === 'auto' && !(await backendAlive()))
  if (!mock) return { api: createApi(), mock }
  const { createMockFetch } = await import('./mock/mockApi')
  return { api: createApi(createMockFetch()), mock }
}
