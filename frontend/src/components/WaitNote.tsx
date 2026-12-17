// Shown next to a "next customer" button while the server picks the next customer
// (with the AI coach this can take several seconds). Display only: the waiting itself
// is App's busy state. The status region stays in the page so screen readers hear the change.
export const NEXT_WAIT_TEXT = '점장이 다음 손님을 고르는 중…'

export default function WaitNote({ show }: { show: boolean }) {
  return (
    <p className="wait-note" role="status" aria-live="polite">
      {show && (
        <>
          <span className="wait-dots" aria-hidden="true"><i /><i /><i /></span>
          {NEXT_WAIT_TEXT}
        </>
      )}
    </p>
  )
}
