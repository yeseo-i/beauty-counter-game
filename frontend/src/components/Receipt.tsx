// The round result as a short receipt. Every number comes from the server.
// What the other result panels already show (asked conditions, mistakes, sales,
// stars, the customer's hidden conditions) is left out here.
import type { Card, Result } from '../api'

function Shade({ card }: { card: Card }) {
  return (
    <span className="receipt-shade">
      <span className="dot" style={{ background: card.hex }} aria-hidden="true" />
      {card.brand} {card.shade_name}
    </span>
  )
}

export default function Receipt({ result, shelf }: { result: Result; shelf: Card[] }) {
  const correct = shelf.filter((c) => result.correct_shade_ids.includes(c.shade_id))
  const picked = shelf.find((c) => c.shade_id === result.recommended_shade_id)
  const st = result.stage
  const sc = result.score
  return (
    <section className="receipt" aria-label="결과 영수증">
      <div className="receipt-head">
        <span className="receipt-title">영수증</span>
        <span className="receipt-sub">{st.day}일차 · 손님 {st.customer_no}/{st.customers_per_day} · {result.round}판</span>
      </div>
      <div className="receipt-line">
        <span>추천</span>
        <span>{picked ? <Shade card={picked} /> : result.recommended_shade_id}</span>
      </div>
      <div className="receipt-line strong">
        <span>판정</span>
        <span className={result.is_correct ? 'ok' : 'ng'}>{result.is_correct ? '정답' : '오답'}</span>
      </div>
      <div className="receipt-line total">
        <span>점수</span>
        <span className="num">추천 {sc.recommendation} + 질문 {sc.questions} = {sc.total}점</span>
      </div>
      <div className="receipt-line">
        <span>어긴 조건</span>
        <span>{result.violated_conditions.join(', ') || '없음'}</span>
      </div>
      <hr />
      <div className="receipt-label">정답 립스틱</div>
      <div className="receipt-correct">
        {correct.map((c) => <Shade key={c.shade_id} card={c} />)}
      </div>
    </section>
  )
}
