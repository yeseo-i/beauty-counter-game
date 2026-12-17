// Shown in the middle of the screen while the server picks the next customer
// (with the AI coach this can take several seconds). Display only: the waiting itself
// is App's busy state. Styled like the manager's note (yellow paper, tape).
// The card fades in after a short delay, so a fast answer (rule coach) does not flash it.
// A status region stays in the page so screen readers hear the change.
export const NEXT_WAIT_TEXT = '점장이 다음 손님을 고르는 중…'

export default function WaitNote({ show }: { show: boolean }) {
  return (
    <>
      <p className="sr-only" role="status" aria-live="polite">{show ? NEXT_WAIT_TEXT : ''}</p>
      {show && (
        <div className="wait-overlay" aria-hidden="true">
          <div className="wait-card">
            <div className="note-tape" />
            <div className="wait-card-head">점장 쪽지</div>
            <p className="wait-card-text">{NEXT_WAIT_TEXT}</p>
            <span className="wait-dots"><i /><i /><i /></span>
          </div>
        </div>
      )}
    </>
  )
}
