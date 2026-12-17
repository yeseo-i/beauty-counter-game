// The start screen: a pixel-art shop front with the game's name on the sign; the short
// introduction, the two start buttons, the three steps and the "게임 방법" button stand on the sidewalk in front
// of the door. Which buttons work and what "continue" points to come from App (records in
// the browser, the server's day summary).
import PixelShop from './PixelShop'

export default function StartScreen({ canContinue, continueLabel, busy, onFresh, onContinue, onHowTo }: {
  canContinue: boolean
  continueLabel: string | null
  busy: boolean
  onFresh: () => void
  onContinue: () => void
  onHowTo: () => void
}) {
  return (
    <main className="start">
      <div className="start-scene">
        <PixelShop />
        <div className="start-sign">
          <h1>Perfect Match</h1>
          <p className="start-sub">오늘의 립 컨설턴트</p>
        </div>

        <div className="start-front">
          <p className="start-intro px-band">점장(AI 코치)이 내 약점을 보고 다음 손님을 골라 보내요.</p>

          <div className="start-buttons">
            <button type="button" className="px-btn px-btn-main" onClick={onFresh} disabled={busy}>
              처음부터 하기
            </button>
            <button type="button" className="px-btn" onClick={onContinue} disabled={busy || !canContinue}>
              이어서 하기
              <span className="px-btn-sub">{canContinue ? continueLabel : '기록이 없어요'}</span>
            </button>
          </div>

          <div className="start-how px-band">
            <h2 className="start-h">이렇게 해요</h2>
            <ol className="start-steps">
              <li><span className="px-num">1</span>손님 말 듣기</li>
              <li><span className="px-num">2</span>질문 3번</li>
              <li><span className="px-num">3</span>진열대에서 추천</li>
            </ol>
            <button type="button" className="px-btn px-btn-small" onClick={onHowTo}>게임 방법</button>
          </div>
        </div>
      </div>
    </main>
  )
}
