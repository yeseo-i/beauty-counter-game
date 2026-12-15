// Our own confirmation window (not the browser's confirm()). Built on <dialog>, so
// focus stays inside and Esc cancels.
import { useEffect, useRef } from 'react'

export default function ConfirmDialog({ title, lines, confirmLabel, danger, busy, onConfirm, onCancel }: {
  title: string
  lines: string[]
  confirmLabel: string
  danger?: boolean
  busy: boolean
  onConfirm: () => void
  onCancel: () => void
}) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const d = ref.current
    if (d && !d.open) d.showModal()
    return () => d?.close()
  }, [])
  return (
    <dialog ref={ref} className="confirm" aria-labelledby="confirm-title"
      onCancel={(e) => { e.preventDefault(); if (!busy) onCancel() }}>
      <h2 id="confirm-title">{title}</h2>
      {lines.map((l) => <p key={l}>{l}</p>)}
      <div className="confirm-buttons">
        <button type="button" className="btn-plain" onClick={onCancel} disabled={busy} autoFocus>
          취소
        </button>
        <button type="button" className={danger ? 'btn-danger' : 'btn-primary'} onClick={onConfirm}
          disabled={busy}>
          {confirmLabel}
        </button>
      </div>
    </dialog>
  )
}
