// The result screen after a recommendation, as 2 x 2 so it fits a 1366x768 laptop
// screen without scrolling (SPEC 18.0):
//   customer (face, line, stars, score) | manager's note
//   question review                     | receipt + next button
// Narrow screens stack them in that reading order: customer, questions, note, receipt.
// Everything shown comes from the server's result.
import type { Card, Look, QuestionFeedback, Result } from '../api'
import Customer from './Customer'
import WaitNote from './WaitNote'
import CounterBackdrop from './CounterBackdrop'
import ManagerNote from './ManagerNote'
import Receipt from './Receipt'
import Stars from './Stars'
import { MOOD_LABEL } from './labels'

type Kind = QuestionFeedback['kind']

// What each icon means (read by screen readers; the line itself says what was learned).
const KIND_NAME: Record<Kind, string> = {
  found: '알아냄',
  repeat: '첫마디에서 이미 들음',
  unrelated: '상관없는 질문',
  missed: '안 물음',
}

function KindIcon({ kind }: { kind: Kind }) {
  return (
    <svg className={`fb-icon fb-icon-${kind}`} viewBox="0 0 20 20" width="20" height="20"
      role="img" aria-label={KIND_NAME[kind]}>
      <circle cx="10" cy="10" r="10" />
      {kind === 'found' && <path d="M5.5 10.3l3 3 6-6.6" />}
      {kind === 'repeat' && (
        <>
          <path d="M14.2 8.2A4.6 4.6 0 1 0 14.4 12" />
          <path d="M14.6 4.6v3.8h-3.8" />
        </>
      )}
      {kind === 'unrelated' && <path d="M6 10h8" />}
      {kind === 'missed' && <path d="M6.5 6.5l7 7M13.5 6.5l-7 7" />}
    </svg>
  )
}

function FeedbackLine({ f }: { f: QuestionFeedback }) {
  return (
    <li className={`fb fb-${f.kind}`}>
      <KindIcon kind={f.kind} />
      <span className="fb-main">
        <span className="fb-topic">{f.topic}</span>
        {f.value !== null && <span className="fb-value">→ {f.value}</span>}
        {f.kind === 'repeat' && <span className="fb-tag">(이미 들음)</span>}
        {f.kind === 'unrelated' && <span className="fb-tag">(상관없음)</span>}
        {f.kind === 'missed' && <span className="fb-tag">(안 물음)</span>}
      </span>
      {f.question && <span className="fb-question">{f.question}</span>}
    </li>
  )
}

export default function ResultView({ result, shelf, look, busy, waiting, onNext, onClose }: {
  result: Result
  shelf: Card[]
  look: Look
  busy: boolean
  waiting: boolean
  onNext: () => void
  onClose: () => void
}) {
  const st = result.stage
  const cust = result.customer
  return (
    <div className="result">
      <section className="reaction" aria-label="손님 반응">
        <div className="counter-scene reaction-scene">
          <CounterBackdrop />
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
          {result.question_feedback.map((f, i) => <FeedbackLine key={i} f={f} />)}
        </ol>
      </section>

      <div className="note-cell">
        <ManagerNote memo={result.coach_memo} />
      </div>

      <div className="desk-cell">
        <Receipt result={result} shelf={shelf} />
        <div className="result-next">
          <WaitNote show={waiting} />
          {st.closes_day ? (
            <button type="button" className="btn-primary" onClick={onClose} disabled={busy}>
              마감 정산 보기
            </button>
          ) : (
            <button type="button" className="btn-primary" onClick={onNext} disabled={busy}
              aria-busy={waiting}>
              다음 손님
            </button>
          )}
        </div>
      </div>
    </div>
  )
}
