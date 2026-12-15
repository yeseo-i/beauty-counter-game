// The lipstick display: three shelves of three. Every case is the same drawing; only
// the bullet and the tester strip change, painted with the shade's inventory hex as is
// (no shadow or shine on top of either).
import type { Card } from '../api'
import { labelsInOrder } from './labels'

export function Lipstick({ hex }: { hex: string }) {
  const bullet = 'M11 58 L11 24 C11 17 15 13 20 11 L29 17 L29 58 Z'
  return (
    <svg className="lipstick" viewBox="0 0 40 112" width="40" height="112" aria-hidden="true">
      {/* outline drawn behind the bullet, so the bullet's colour is not covered */}
      <path d={bullet} fill="none" stroke="#2b2622" strokeWidth="3" strokeLinejoin="round" />
      <path d={bullet} fill={hex} />
      <rect x="9" y="56" width="22" height="12" fill="#3a3436" />
      <rect x="6" y="66" width="28" height="4" fill="#a39788" />
      <rect x="6" y="70" width="28" height="40" rx="2" fill="#2b2622" />
    </svg>
  )
}

type Mark = 'correct' | 'picked-wrong' | 'picked-correct' | null

function Slot({ card, selected, mark, disabled, onPick }: {
  card: Card
  selected: boolean
  mark: Mark
  disabled: boolean
  onPick: () => void
}) {
  const labels = labelsInOrder(card)
  return (
    <button type="button" className={`slot${selected ? ' is-selected' : ''}`}
      onClick={onPick} disabled={disabled} aria-pressed={selected}
      aria-label={`${card.brand} ${card.shade_name}, ${labels.join(', ')}`}>
      <span className="slot-stand">
        <span className="goods">
          <Lipstick hex={card.hex} />
          <span className="strip" style={{ background: card.hex }} />
        </span>
      </span>
      <span className="price-tag">
        {mark && (
          <span className={`tag-mark mark-${mark}`}>
            {mark === 'correct' && '정답'}
            {mark === 'picked-correct' && '추천 · 정답'}
            {mark === 'picked-wrong' && '추천함'}
          </span>
        )}
        <span className="tag-labels">
          {labels.map((l) => <span className="store-label" key={l}>{l}</span>)}
        </span>
        <span className="tag-brand">{card.brand}</span>
        <span className="tag-shade">{card.shade_name}</span>
      </span>
    </button>
  )
}

export default function Shelf({ cards, selected, done, correctIds, pickedId, disabled, onPick }: {
  cards: Card[]
  selected: string | null
  done: boolean
  correctIds: string[]
  pickedId: string | null
  disabled: boolean
  onPick: (id: string) => void
}) {
  const rows = [cards.slice(0, 3), cards.slice(3, 6), cards.slice(6, 9)]
  function mark(card: Card): Mark {
    if (!done) return null
    const correct = correctIds.includes(card.shade_id)
    const picked = card.shade_id === pickedId
    if (picked) return correct ? 'picked-correct' : 'picked-wrong'
    return correct ? 'correct' : null
  }
  return (
    <section className="display" aria-label="진열대">
      <h2 className="panel-title">립스틱 진열대</h2>
      {rows.map((row, i) => (
        <div className="shelf-row" key={i}>
          <div className="shelf-items">
            {row.map((card) => (
              <Slot key={card.shade_id} card={card}
                selected={done ? card.shade_id === pickedId : card.shade_id === selected}
                mark={mark(card)} disabled={disabled}
                onPick={() => onPick(card.shade_id)} />
            ))}
          </div>
        </div>
      ))}
    </section>
  )
}
