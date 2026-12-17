// End-of-day settlement (SPEC 18.6). Every number is from /api/day/summary.
// The manager's journal on top (SPEC 18.11) is from /api/day/journal; shown as given.
import type { DayJournal, DaySummary } from '../api'
import Stars from './Stars'
import WaitNote from './WaitNote'
import { deciderName, weaknessName } from './labels'

function ScoreBars({ summary }: { summary: DaySummary }) {
  // One series, magnitude: thin bars on a shared 0-100 axis, no legend.
  // The table below lists every value, so the chart needs no number on each bar.
  const h = 96
  return (
    <figure className="scorebars">
      <figcaption>판별 점수</figcaption>
      <div className="scorebars-plot" style={{ height: h }}>
        <div className="scorebars-grid" style={{ bottom: h / 2 }} aria-hidden="true" />
        {summary.rounds.map((r) => (
          <div className="scorebar-col" key={r.round}
            title={`손님 ${r.customer_no} (${r.round}판): ${r.total}점`}>
            <div className="scorebar" style={{ height: Math.max(2, (r.total / 100) * h) }} />
          </div>
        ))}
      </div>
      <div className="scorebars-axis" aria-hidden="true">
        {summary.rounds.map((r) => <span key={r.round}>{r.customer_no}</span>)}
      </div>
      <div className="scorebars-scale muted small">세로 0~100점 · 가운데 선 50점 · 가로 손님 번호</div>
    </figure>
  )
}

function JournalLetter({ day, journal, failed }: {
  day: number
  journal: DayJournal | null
  failed: boolean
}) {
  return (
    <article className="letter" aria-label="점장의 마감 일지">
      <div className="letter-head">
        {day}일차 · {journal?.by === 'auto' ? '점장의 마감 메모' : 'AI 점장의 마감 일지'}
      </div>
      {journal ? (
        <>
          <p className="letter-body">{journal.text}</p>
          <p className={journal.by === 'ai' ? 'letter-sign' : 'letter-sign auto'}>— {journal.signature}</p>
        </>
      ) : (
        <p className="letter-body letter-wait">
          {failed ? '일지를 불러오지 못했어요. 새로고침하면 다시 받아 와요.' : '점장이 일지를 쓰고 있어요…'}
        </p>
      )}
    </article>
  )
}

export default function DayClose({ summary, journal, journalFailed, onNextDay, busy, waiting }: {
  summary: DaySummary
  journal: DayJournal | null
  journalFailed: boolean
  onNextDay: () => void
  busy: boolean
  waiting: boolean
}) {
  return (
    <section className="dayclose" aria-label="마감 정산">
      <header className="dayclose-head">
        <h2>{summary.day}일차 마감 정산</h2>
        <div className="dayclose-next">
          <WaitNote show={waiting} />
          <button type="button" className="btn-primary" onClick={onNextDay} disabled={busy}
            aria-busy={waiting}>
            {summary.day + 1}일차 시작
          </button>
        </div>
      </header>

      <JournalLetter day={summary.day} journal={journal} failed={journalFailed} />

      <div className="dayclose-figures">
        <div className="figure">
          <div className="figure-label">오늘 가상 매출</div>
          <div className="figure-value num">{summary.sales_units}</div>
          <div className="muted small">저가 1 · 중가 2 · 고가 3, 정답일 때만</div>
        </div>
        <div className="figure">
          <div className="figure-label">평균 만족도</div>
          <div className="figure-value">
            {summary.satisfaction_avg === null ? '—' : (
              <><Stars value={summary.satisfaction_avg} max={summary.max_stars} size="lg" />
                <span className="num"> {summary.satisfaction_avg.toFixed(1)}</span></>
            )}
          </div>
          <div className="muted small">별 {summary.stars_total} / {summary.customers_done * summary.max_stars}</div>
        </div>
        <div className="figure">
          <div className="figure-label">맞힌 손님</div>
          <div className="figure-value num">{summary.correct_count} / {summary.customers_done}</div>
          <div className="muted small">평균 {summary.score_avg ?? '—'}점</div>
        </div>
        <div className="figure">
          <div className="figure-label">자주 한 실수</div>
          {summary.frequent_mistakes.length === 0 ? (
            <div className="figure-value">없음</div>
          ) : (
            <ol className="mistakes">
              {summary.frequent_mistakes.map((m) => (
                <li key={m.condition}><b>{m.condition}</b> <span className="num">{m.count}번</span></li>
              ))}
            </ol>
          )}
        </div>
      </div>

      <ScoreBars summary={summary} />

      <div className="dayclose-notes">
        <h3>오늘 점장이 보낸 손님과 이유</h3>
        <table className="day-table">
          <thead>
            <tr>
              <th>손님</th><th>보낸 손님</th><th>난이도</th><th>연습할 약점</th>
              <th>정한 쪽</th><th>이유</th><th>점수</th><th>실수</th>
            </tr>
          </thead>
          <tbody>
            {summary.rounds.map((r) => (
              <tr key={r.round}>
                <td className="num">{r.customer_no}<span className="muted small"> ({r.round}판)</span></td>
                <td>{r.customer_type}</td>
                <td>{r.difficulty}</td>
                <td>{r.decided_by === 'start' ? '—' : weaknessName(r.target_weakness)}</td>
                <td>{deciderName(r.decided_by)}</td>
                <td className="reason">
                  {r.reason}
                  {r.fallback_reason && <div className="muted small">대체 이유: {r.fallback_reason}</div>}
                </td>
                <td className="num">{r.total}</td>
                <td>{r.mistake_conditions.join(', ') || '없음'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}
