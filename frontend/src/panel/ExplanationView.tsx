import type { Card, Explanation } from '../api/types'
import { MiniCover } from '../ui/Cover'
import { BASIS, GROUP, formatNumber, formatSigned } from '../ui/labels'
import './ExplanationView.css'

type Props = {
  explanation: Explanation
  cardFor: (appId: number) => Promise<Card | null>
  compact?: boolean
}

/** «Почему показали»: основание, фраза, на что похожа, вход SASRec, вклады признаков, альтернативы, оценки. */
export function ExplanationView({ explanation, cardFor, compact = false }: Props) {
  const basis = BASIS[explanation.basis]
  const maxContribution = Math.max(...explanation.reasons.map((r) => Math.abs(r.contribution)), 1e-9)
  const { scores } = explanation

  return (
    <div className="why">
      <div className="why__head">
        <span className={`basis basis--${explanation.basis}`} title={basis.hint}>
          {basis.label}
        </span>
        <span className="why__hint">{basis.hint}</span>
      </div>
      <p className="why__summary">{explanation.summary}</p>

      {explanation.rank_change && (
        <div className="rank-change" aria-label="Как изменилось место карточки">
          <span className="rank-change__numbers">
            {explanation.rank_change.before == null ? '> топ' : formatNumber(explanation.rank_change.before)}
            <span aria-hidden="true"> → </span>
            {formatNumber(explanation.rank_change.after)}
          </span>
          <span className="rank-change__text">
            {explanation.rank_change.before == null
              ? 'до ответа не входила в кандидаты'
              : `место до ответа и сейчас`}{' '}
            — после «{explanation.rank_change.answer.answer === 'interesting' ? 'интересно' : 'неинтересно'}» на «
            {explanation.rank_change.answer.title}»
          </span>
        </div>
      )}

      {explanation.similar_to.length > 0 && (
        <div className="why__block">
          <h4>Похожа на</h4>
          <ul className="similar">
            {explanation.similar_to.map((game) => (
              <li key={game.app_id}>
                <MiniCover appId={game.app_id} title={game.title} cardFor={cardFor} />
                <span className="similar__title">{game.title}</span>
                <span className="similar__value">{formatNumber(game.similarity)}</span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {explanation.sequence && explanation.sequence.input && explanation.sequence.input.length > 0 && (
        <div className="why__block">
          <h4>История: что играют после этого</h4>
          <p className="sequence">
            {explanation.sequence.input.map((g) => (
              <span key={g.app_id} className="sequence__item">
                {g.title}
              </span>
            ))}
            <span className="sequence__item sequence__item--target">{explanation.title}</span>
          </p>
          {explanation.sequence.rank != null && (
            <p className="muted small">SASRec ставит её на {formatNumber(explanation.sequence.rank)}-е место во всём каталоге</p>
          )}
        </div>
      )}

      {explanation.reasons.length > 0 && (
        <div className="why__block">
          <h4>Главные причины (реранкер)</h4>
          <ul className="reasons">
            {explanation.reasons.map((reason) => {
              const width = (Math.abs(reason.contribution) / maxContribution) * 50
              return (
                <li key={reason.feature} title={reason.feature}>
                  <span className="reasons__title">
                    {reason.title} <small>· {GROUP[reason.group]}</small>
                  </span>
                  <span className="reasons__bar" aria-hidden="true">
                    <span
                      className={reason.contribution >= 0 ? 'reasons__fill reasons__fill--up' : 'reasons__fill reasons__fill--down'}
                      style={reason.contribution >= 0 ? { left: '50%', width: `${width}%` } : { right: '50%', width: `${width}%` }}
                    />
                  </span>
                  <span className="reasons__value">{formatSigned(reason.contribution)}</span>
                </li>
              )
            })}
          </ul>
        </div>
      )}

      {!compact && explanation.alternatives && explanation.alternatives.length > 0 && (
        <div className="why__block">
          <h4>Ещё рассматривали</h4>
          <ol className="alternatives">
            {explanation.alternatives.map((alt) => (
              <li key={alt.app_id}>
                <span>{alt.title}</span>
                {alt.final != null && <span className="muted">{formatNumber(alt.final)}</span>}
              </li>
            ))}
          </ol>
        </div>
      )}

      <details className="why__scores">
        <summary>Оценки на каждом шаге</summary>
        <table className="why__scores-table">
          <thead>
            <tr>
              <th scope="col">Шаг</th>
              <th scope="col">Значение</th>
            </tr>
          </thead>
          <tbody>
            {scores.formula != null && (
              <tr>
                <th scope="row">Формула (профиль + популярность)</th>
                <td>
                  {formatNumber(scores.formula)}
                  {scores.formula_rank != null && <small> · {formatNumber(scores.formula_rank)}-е место</small>}
                </td>
              </tr>
            )}
            <tr>
              <th scope="row">SASRec</th>
              <td>{scores.sequence == null ? '—' : formatNumber(scores.sequence)}</td>
            </tr>
            <tr>
              <th scope="row">Отбор кандидатов</th>
              <td>
                {formatNumber(scores.candidate_rank)} из {formatNumber(scores.candidates)}
              </td>
            </tr>
            <tr>
              <th scope="row">Реранкер</th>
              <td>{scores.ranker == null ? '— (режим без модели)' : formatNumber(scores.ranker)}</td>
            </tr>
            {scores.quality_bonus != null && (
              <tr>
                <th scope="row">Поправка на качество</th>
                <td>{formatSigned(scores.quality_bonus)}</td>
              </tr>
            )}
            {scores.diversity_penalty != null && (
              <tr>
                <th scope="row">Штраф за однообразие</th>
                <td>{formatSigned(scores.diversity_penalty)}</td>
              </tr>
            )}
          </tbody>
          <tfoot>
            <tr>
              <th scope="row">Итог</th>
              <td>{formatNumber(scores.final)}</td>
            </tr>
          </tfoot>
        </table>
      </details>
    </div>
  )
}
