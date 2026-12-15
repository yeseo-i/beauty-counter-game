// The manager's note: why this customer was sent (the coach decision of the round
// just played). While a round is open it stays folded and has no content at all:
// the server has not sent it (SPEC 14.3).
import type { CoachMemo } from '../api'
import { deciderName, weaknessName } from './labels'

export function FoldedNote() {
  return (
    <aside className="note note-folded" aria-label="점장 쪽지 (접힘)">
      <div className="note-fold-title">점장 쪽지</div>
      <div className="note-fold-text">접혀 있어요. 손님에게 추천을 마치면 결과 화면에서 펼쳐집니다.</div>
    </aside>
  )
}

export default function ManagerNote({ memo }: { memo: CoachMemo }) {
  const s = memo.settings
  const d = memo.decision
  const isStart = d.decided_by === 'start'
  return (
    <aside className="note" aria-label="점장 쪽지">
      <div className="note-tape" aria-hidden="true" />
      <div className="note-head">점장 쪽지 · {memo.round}판</div>

      <section className="note-part">
        <h3>이번에 보낸 손님</h3>
        <p className="note-sent">
          <b>{s.customer_type}</b>
          <span className="sep">·</span>난이도 {s.difficulty}{s.level_up ? ' (한 단계 올림)' : ''}
          <span className="sep">·</span>힌트 {s.hint ? '있음' : '없음'}
        </p>
        {!isStart && (
          <p className="note-sub">연습할 약점: {weaknessName(d.target_weakness)}</p>
        )}
      </section>

      <section className="note-part">
        <h3>이유</h3>
        <p className="note-reason">{isStart ? '시작 설정' : d.reason}</p>
        {isStart && <p className="note-sub">1판은 코치 없이 정해진 시작 설정으로 보냈어요.</p>}
      </section>

      <section className="note-part">
        <h3>정한 사람</h3>
        <p className="note-who">{deciderName(d.decided_by)}</p>
        {d.fallback_reason && (
          <p className="note-sub">AI 점장 대신 단순 코치가 정한 이유: {d.fallback_reason}</p>
        )}
      </section>
    </aside>
  )
}
