// The tester spot: the picked shade swatched large on the back of a hand, with the
// store labels written beside it (never on top of the colour).
import type { Card } from '../api'
import { labelsInOrder } from './labels'

function HandSwatch({ hex }: { hex: string }) {
  // The back of a left hand seen from above, fingers to the right.
  const skin = '#e8e1da'   // neutral, low-saturation, so it does not tint the swatch
  const edge = '#b3a89d'
  return (
    <svg className="hand" viewBox="0 0 280 160" role="img" aria-label="손등 발색">
      <g fill={skin} stroke={edge} strokeWidth="1.6" strokeLinejoin="round">
        {/* fingers, drawn first so the hand covers their roots */}
        <rect x="168" y="38" width="92" height="22" rx="11" />
        <rect x="174" y="62" width="100" height="22" rx="11" />
        <rect x="172" y="86" width="94" height="22" rx="11" />
        <rect x="164" y="110" width="78" height="20" rx="10" />
        {/* thumb */}
        <path d="M120 40 C132 18 160 8 182 14 C192 17 192 28 182 31 C164 36 150 44 142 56 Z" />
        {/* back of the hand and wrist */}
        <path d="M0 58 C40 52 80 46 110 40 C140 34 170 36 186 50 C196 64 198 104 186 122
                 C172 136 140 140 110 138 C80 136 40 132 0 130 Z" />
      </g>
      {/* swatch: the shade's hex exactly, nothing drawn over it */}
      <path d="M44 84 C60 70 100 66 140 66 C160 66 176 70 180 80 C182 92 172 100 156 102
               C124 106 88 108 62 106 C46 104 38 94 44 84 Z"
        fill={hex} />
    </svg>
  )
}

export default function Tester({ card, children }: { card: Card | null; children?: React.ReactNode }) {
  return (
    <section className="tester" aria-label="테스터">
      <h2 className="panel-title">테스터</h2>
      {card === null ? (
        <p className="tester-empty">진열대에서 립스틱을 고르면 여기서 발라 볼 수 있어요.</p>
      ) : (
        <>
          <HandSwatch hex={card.hex} />
          <div className="tester-chip-row">
            <span className="tester-chip" style={{ background: card.hex }} aria-hidden="true" />
            <div>
              <div className="tester-brand">{card.brand}</div>
              <div className="tester-shade">{card.shade_name}</div>
              <div className="tester-product">{card.product_name}</div>
            </div>
          </div>
          <div className="tester-labels">
            {labelsInOrder(card).map((l) => <span className="store-label big" key={l}>{l}</span>)}
          </div>
        </>
      )}
      {children}
    </section>
  )
}
