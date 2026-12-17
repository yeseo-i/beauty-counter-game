import Stars from './Stars'

export default function TopBar({ dayLabel, sales, satisfaction, maxStars, difficulty, coachNote,
  onRestartDay, onRestartAll, onStartScreen, onHowTo, restartDisabled }: {
  dayLabel: string
  sales: number | null
  satisfaction: number | null
  maxStars: number
  difficulty: string | null
  coachNote: string
  onRestartDay: () => void
  onRestartAll: () => void
  onStartScreen: () => void
  onHowTo: () => void
  restartDisabled: boolean
}) {
  return (
    <header className="topbar">
      <div className="topbar-store">
        <span className="store-name">Perfect Match</span>
        <span className="store-day">{dayLabel}</span>
      </div>
      <dl className="topbar-stats">
        <div>
          <dt>가상 매출</dt>
          <dd className="num">{sales ?? 0}</dd>
        </div>
        <div>
          <dt>오늘 만족도</dt>
          <dd>
            {satisfaction === null ? <span className="muted">아직 없음</span> : (
              <><Stars value={satisfaction} max={maxStars} /> <span className="num">{satisfaction.toFixed(1)}</span></>
            )}
          </dd>
        </div>
        {difficulty && (
          <div>
            <dt>난이도</dt>
            <dd>{difficulty}</dd>
          </div>
        )}
      </dl>
      <div className="topbar-right">
        <div className="topbar-coach">{coachNote}</div>
        <div className="topbar-actions">
          <button type="button" className="btn-plain" onClick={onRestartDay} disabled={restartDisabled}>
            오늘 다시하기
          </button>
          <button type="button" className="btn-link" onClick={onRestartAll} disabled={restartDisabled}>
            처음부터 다시하기
          </button>
          <button type="button" className="btn-link" onClick={onStartScreen} disabled={restartDisabled}>
            시작 화면
          </button>
          <button type="button" className="btn-plain" onClick={onHowTo}>
            게임 방법
          </button>
        </div>
      </div>
    </header>
  )
}
