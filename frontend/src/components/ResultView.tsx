// The result screen after a recommendation, as 2 rows x 2 columns so it fits a
// 1366x768 laptop screen without scrolling (stacked on narrow screens):
//   reaction (face, line, stars, score) | manager's note + next button
//   short receipt                       | what the customer wanted + question feedback
// Everything shown comes from the server's result.
import type { Card, Look, Result } from '../api'
import Customer from './Customer'
import ManagerNote from './ManagerNote'
import Receipt from './Receipt'
import Stars from './Stars'
import { MOOD_LABEL } from './labels'

const FEEDBACK_MARK: Record<string, string> = {
  found: '알아냄',
  repeat: '다시 물음',
  unrelated: '상관없음',
  missed: '안 물음',
}

export default function ResultView({ result, shelf, look, busy, onNext, onClose }: {
  result: Result
  shelf: Card[]
  look: Look
  busy: boolean
  onNext: () => void
  onClose: () => void
}) {
  const st = result.stage
  const cust = result.customer
  return (
    <div className="result">
      <section className="reaction" aria-label="손님 반응">
        <div className="counter-scene reaction-scene">
          <Customer look={look} mood={st.reaction.mood} />
          <div className="bubble bubble-reaction" aria-live="polite">{st.reaction.line}</div>
          <div className="counter-top" aria-hidden="true" />
        </div>
        <div className="reaction-strip">
          <Stars value={st.stars} max={st.max_stars} size="lg" />
          <span className="reaction-label">{MOOD_LABEL[st.reaction.mood]}</span>
          <span className="reaction-score num">{result.score.total}점</span>
          <span className="reaction-sales">가상 매출 +{st.sales_units}</span>
        </div>
      </section>

      <div className="note-cell">
        <ManagerNote memo={result.coach_memo} />
        <div className="result-next">
          {st.closes_day ? (
            <button type="button" className="btn-primary" onClick={onClose} disabled={busy}>
              마감 정산 보기
            </button>
          ) : (
            <button type="button" className="btn-primary" onClick={onNext} disabled={busy}>
              다음 손님
            </button>
          )}
        </div>
      </div>

      <Receipt result={result} shelf={shelf} />

      <section className="feedback" aria-label="질문 돌아보기">
        <h2 className="panel-title">질문 돌아보기</h2>
        <p className="wanted">
          <span className="wanted-label">손님이 원한 것</span>
          {Object.entries(cust.conditions).map(([c, v]) => (
            <span key={c} className="wanted-item">
              {c} {v}{c === cust.first_words_condition && <span className="muted small"> (첫마디)</span>}
            </span>
          ))}
        </p>
        {result.question_feedback.length === 0 && <p className="muted">질문이 없었어요.</p>}
        <ol className="feedback-list">
          {result.question_feedback.map((f, i) => (
            <li key={i} className={`fb fb-${f.kind}`}>
              <span className="fb-mark">{FEEDBACK_MARK[f.kind]}</span>
              <span className="fb-text">{f.text}</span>
              {f.question && <span className="fb-question">{f.question}</span>}
            </li>
          ))}
        </ol>
      </section>
    </div>
  )
}
