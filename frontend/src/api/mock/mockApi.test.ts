// Мок проверяется самим контрактом: каждый ответ валидируется схемой из docs/openapi.yaml.
// @vitest-environment node
import { readFileSync } from 'node:fs'
import { Ajv2020 } from 'ajv/dist/2020.js'
import addFormats from 'ajv-formats'
import { beforeEach, describe, expect, it } from 'vitest'
import { parse } from 'yaml'
import { ApiError, createApi, type Api } from '../client'
import { createMockFetch } from './mockApi'

const contract = parse(readFileSync(new URL('../../../../docs/openapi.yaml', import.meta.url), 'utf-8'))
const ajv = new Ajv2020({ strict: false, allErrors: true })
addFormats.default(ajv)
ajv.addSchema({ $id: 'contract', components: contract.components })

function expectSchema(name: string, data: unknown, array = false) {
  const ref = { $ref: `contract#/components/schemas/${name}` }
  const validate = ajv.compile(array ? { type: 'array', items: ref } : ref)
  expect(validate(data), `${name}: ${ajv.errorsText(validate.errors)}`).toBe(true)
}

let api: Api

beforeEach(() => {
  api = createApi(createMockFetch({ storage: 'memory', random: () => 0.1 }), 'http://stand.test')
})

async function expectError(promise: Promise<unknown>, status: number, code: string) {
  const error = await promise.catch((e: unknown) => e)
  expect(error).toBeInstanceOf(ApiError)
  expect((error as ApiError).status).toBe(status)
  expect((error as ApiError).code).toBe(code)
  expectSchema('Error', { code: (error as ApiError).code, message: (error as ApiError).message })
}

describe('мок по контракту', () => {
  it('валидатор ловит ответ не по схеме', () => {
    const validate = ajv.compile({ $ref: 'contract#/components/schemas/Card' })
    expect(validate({ app_id: '1', title: 'x' })).toBe(false)
    expect(ajv.compile({ $ref: 'contract#/components/schemas/Explanation' })({ basis: 'magic' })).toBe(false)
  })

  it('каталог: health, жанры, карточка, карта', async () => {
    expectSchema('Health', await api.health())
    const genres = await api.genres()
    expectSchema('Genre', genres, true)
    expect(genres.length).toBeGreaterThan(5)
    expectSchema('Card', await api.game(272081))
    await expectError(api.game(1), 404, 'not_found')
    const map = await api.map()
    expectSchema('GameMap', map)
    expect(map.points.length).toBeGreaterThan(1000)
  })

  it('сессия: жанры → карточки → ответы → результат → понравившиеся', async () => {
    const session = await api.createSession(['race', 'puzzles'])
    expectSchema('Session', session)
    expect(session.mode).toBe('personal') // по умолчанию — наша модель
    expect(session.manual_mode).toBe(false)

    const first = await api.next(session.session_id)
    expectSchema('NextCard', first)
    expect(first.position).toBe(1)
    expect(first.explanation?.basis).toBe('genres')
    expect(first.profile?.stage).toBe('genres')
    expect((await api.next(session.session_id)).card?.app_id).toBe(first.card?.app_id) // без ответа — та же

    const answered = await api.answer(session.session_id, { app_id: first.card!.app_id, answer: 'interesting' })
    expectSchema('AnswerResult', answered)
    expect(answered.profile.stage).toBe('personal')
    expect(answered.profile.liked_count).toBe(1)
    expect(answered.next?.position).toBe(2)
    expect(answered.next?.card?.app_id).not.toBe(first.card?.app_id)
    expect(first.explanation?.rank_change).toBeNull() // первая карточка — сравнивать не с чем
    expect(answered.next?.explanation?.rank_change?.answer).toMatchObject({ app_id: first.card!.app_id, answer: 'interesting' })
    expect(answered.next?.explanation?.rank_change?.after).toBe(1)

    const second = answered.next!.card!
    const created = await api.result(session.session_id, { app_id: second.app_id, liked: true, played_seconds: 240 })
    expectSchema('PlayResult', created.result)
    expectSchema('Profile', created.profile)
    expect(created.profile.liked_count).toBe(2)
    expect(created.result.position).toBe(2)

    const state = await api.sessionState(session.session_id)
    expectSchema('SessionState', state)
    expect(state.liked.map((c) => c.app_id)).toEqual([first.card!.app_id, second.app_id])
    expect(state.shown[1].result).toBe(true)
    expectSchema('PlayResult', await api.results(session.session_id), true)
  })

  it('объяснения и профиль с вектором', async () => {
    const { session_id } = await api.createSession([], 'personal')
    await expectError(api.latestExplanation(session_id), 404, 'not_found')
    const first = await api.next(session_id)
    expect(first.explanation?.basis).toBe('popular')
    expect(first.profile?.map.profile).toBeNull()
    const next = (await api.answer(session_id, { app_id: first.card!.app_id, answer: 'interesting' })).next!

    const latest = await api.latestExplanation(session_id)
    expectSchema('Explanation', latest)
    expect(latest.app_id).toBe(next.card!.app_id)
    expect(['preferences', 'history', 'quality']).toContain(latest.basis)
    expect(latest.reasons.length).toBeGreaterThan(0)
    expectSchema('Explanation', await api.explanation(session_id, first.card!.app_id))

    const profile = await api.profile(session_id, true)
    expectSchema('Profile', profile)
    expect(profile.vector?.content).toHaveLength(256)
    expect(profile.vector?.cf).toHaveLength(128)
    expect((await api.profile(session_id)).vector).toBeUndefined()
  })

  it('режим «Популярное»: без реранкера и причин', async () => {
    const { session_id, manual_mode } = await api.createSession([], 'base')
    expect(manual_mode).toBe(true)
    const first = await api.next(session_id)
    const next = (await api.answer(session_id, { app_id: first.card!.app_id, answer: 'interesting' })).next!
    expect(next.explanation?.basis).toBe('popular')
    expect(next.explanation?.scores.ranker).toBeNull()
    expect(next.explanation?.reasons).toEqual([])
  })

  it('ошибки как у сервера: 404, 409, 422', async () => {
    await expectError(api.next('00000000-0000-4000-8000-000000000000'), 404, 'not_found')
    const { session_id } = await api.createSession([])
    await api.next(session_id)
    await expectError(api.answer(session_id, { app_id: 1, answer: 'interesting' }), 409, 'not_shown')
    await expectError(api.result(session_id, { app_id: 1, liked: true }), 409, 'not_shown')
    await expectError(api.createSession(Array(11).fill('race')), 422, 'invalid')
  })

  it('полный сброс профиля: сессия удаляется, сводка — без неё', async () => {
    const { session_id } = await api.createSession(['race'])
    const card = (await api.next(session_id)).card!
    await api.answer(session_id, { app_id: card.app_id, answer: 'interesting', next: false })
    expect((await api.stats()).modes.reduce((n, m) => n + m.sessions, 0)).toBe(1)
    await api.deleteSession(session_id)
    await expectError(api.sessionState(session_id), 404, 'not_found')
    expect((await api.stats()).modes.every((m) => m.sessions === 0 && m.cards === 0)).toBe(true)
    await expectError(api.deleteSession(session_id), 404, 'not_found')
  })

  it('смена жанров без сброса: ответы остаются, карточка без ответа — заново', async () => {
    const { session_id } = await api.createSession(['race'])
    const first = (await api.next(session_id)).card!
    const pending = (await api.answer(session_id, { app_id: first.app_id, answer: 'interesting' })).next!.card!
    const updated = await api.changeGenres(session_id, ['puzzles', 'puzzles'])
    expectSchema('Session', updated)
    expect(updated.genres).toEqual(['puzzles'])
    const state = await api.sessionState(session_id)
    expect(state.shown.map((s) => s.card.app_id)).toEqual([first.app_id])
    expect(state.liked.map((c) => c.app_id)).toEqual([first.app_id])
    expect((await api.next(session_id)).position).toBe(2)
    const change = (await api.journal(session_id)).events.find((e) => e.kind === 'genres')
    expect(change).toMatchObject({ genres: ['puzzles'], replaced_app_id: pending.app_id })
    await expectError(api.changeGenres(session_id, ['nope']), 422, 'invalid_genre')
  })

  it('журнал: показы, ответы, переходы в игры, результаты', async () => {
    const { session_id } = await api.createSession(['race'])
    const first = (await api.next(session_id)).card!
    const second = (await api.answer(session_id, { app_id: first.app_id, answer: 'not_interesting' })).next!.card!
    const launch = await api.launch(session_id, second.app_id, 'link')
    expectSchema('Launch', launch)
    await api.result(session_id, { app_id: second.app_id, liked: true, played_seconds: 30 })
    await expectError(api.launch(session_id, 1, 'window'), 409, 'not_shown')

    const journal = await api.journal(session_id)
    expectSchema('Journal', journal)
    expect(journal.events.map((e) => e.kind)).toEqual(['impression', 'answer', 'impression', 'launch', 'result'])
    expect(journal.events[0]).toMatchObject({ position: 1, app_id: first.app_id, title: first.title })
    expect(journal.events[3]).toMatchObject({ app_id: second.app_id, source: 'link' })

    // в игру уже переходили — смена жанров карточку не выкидывает
    const third = (await api.next(session_id)).card!
    await api.launch(session_id, third.app_id, 'window')
    await api.changeGenres(session_id, [])
    expect((await api.next(session_id)).card?.app_id).toBe(third.app_id)
  })

  it('сводка живого теста — только сессии со случайным режимом', async () => {
    const random = await api.createSession(['race'])
    const card = (await api.next(random.session_id)).card!
    await api.answer(random.session_id, { app_id: card.app_id, answer: 'interesting', next: false })
    await api.createSession([], 'base') // ручной режим — не считается
    const stats = await api.stats()
    expectSchema('Stats', stats)
    const personal = stats.modes.find((m) => m.mode === 'personal')!
    expect(personal.sessions).toBe(1)
    expect(personal.interesting_share).toBe(1)
    expect(stats.modes.find((m) => m.mode === 'base')!.sessions).toBe(0)
  })
})
