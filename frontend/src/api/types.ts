// Типы из контракта docs/openapi.yaml (schema.d.ts генерируется: bun run gen:api). Руками не пишем.
import type { components } from './schema'

type Schemas = components['schemas']

export type Card = Schemas['Card']
export type Genre = Schemas['Genre']
export type GameMap = Schemas['GameMap']
export type Health = Schemas['Health']
export type Session = Schemas['Session']
export type SessionCreate = Schemas['SessionCreate']
export type SessionState = Schemas['SessionState']
export type ShownCard = SessionState['shown'][number]
export type NextCard = Schemas['NextCard']
export type AnswerCreate = Schemas['AnswerCreate']
export type AnswerResult = Schemas['AnswerResult']
export type PlayResultCreate = Schemas['PlayResultCreate']
export type PlayResult = Schemas['PlayResult']
export type Profile = Schemas['Profile']
export type MapPoint = Schemas['MapPoint']
export type SimilarGame = Schemas['SimilarGame']
export type Explanation = Schemas['Explanation']
export type Stats = Schemas['Stats']
export type ApiErrorBody = Schemas['Error']

export type Mode = Session['mode']
export type Answer = AnswerCreate['answer']
export type Basis = Explanation['basis']
export type Stage = Profile['stage']
