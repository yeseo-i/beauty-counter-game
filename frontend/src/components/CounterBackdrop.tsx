// Back of the counter, behind the customer: hand-drawn SVG, no outside images.
// Only decoration: no people, logos or text. The middle-left, where the customer
// stands, stays plain; shelves sit to the right, faint and blurred, so the
// customer and the speech bubble stay easy to see.
// Lit wall with two long shelves and downlights; a soft light niche behind the customer.
// Used in the play counter and the result screen's reaction box.

// Small blurred products on a shelf: [x, width, height, colour] from the shelf line up.
type Item = [number, number, number, string]

function Products({ y, items }: { y: number; items: Item[] }) {
  return (
    <>
      {items.map(([x, w, h, c], i) => (
        <rect key={i} x={x} y={y - h} width={w} height={h} rx={Math.min(w / 2, 3)} fill={c} />
      ))}
    </>
  )
}

const ROSE = '#d9a9a3'
const BLUSH = '#e8c3bb'
const NUDE = '#dcc0a8'
const CREAM = '#f1e3d3'
const MAUVE = '#c99a9a'
const GOLD = '#d8c19a'

export default function CounterBackdrop() {
  return (
    <svg className="backdrop" viewBox="0 0 360 250" preserveAspectRatio="xMinYMax slice"
      aria-hidden="true" focusable="false">
      <defs>
        <linearGradient id="bd-wall" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#f6ece5" />
          <stop offset="1" stopColor="#eddcd1" />
        </linearGradient>
        <radialGradient id="bd-niche" cx="0.5" cy="0.35" r="0.7">
          <stop offset="0" stopColor="#fffaf5" />
          <stop offset="1" stopColor="#f6ebe2" />
        </radialGradient>
        <linearGradient id="bd-beam" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#fffaf2" stopOpacity="0.9" />
          <stop offset="1" stopColor="#fffaf2" stopOpacity="0" />
        </linearGradient>
        <filter id="bd-soft" x="-5%" y="-5%" width="110%" height="110%">
          <feGaussianBlur stdDeviation="1.1" />
        </filter>
      </defs>

      <rect width="360" height="250" fill="url(#bd-wall)" />
      {/* faint wall panels */}
      <g stroke="#e4d2c6" strokeWidth="1">
        <line x1="190" y1="0" x2="190" y2="250" />
        <line x1="275" y1="0" x2="275" y2="250" />
      </g>

      {/* light niche behind the customer, kept empty */}
      <path d="M22 250 V70 a74 60 0 0 1 148 0 V250 Z" fill="url(#bd-niche)"
        stroke="#ead9cc" strokeWidth="1.5" />

      {/* downlights */}
      <g>
        <polygon points="226,0 246,0 268,130 204,130" fill="url(#bd-beam)" opacity="0.55" />
        <polygon points="306,0 326,0 348,130 284,130" fill="url(#bd-beam)" opacity="0.55" />
        <polygon points="86,0 106,0 136,110 56,110" fill="url(#bd-beam)" opacity="0.45" />
      </g>

      {/* shelves with products, right side, blurred and pale */}
      <g filter="url(#bd-soft)" opacity="0.6">
        <rect x="196" y="140" width="160" height="5" rx="1.5" fill="#d8c2b0" />
        <Products y={140} items={[
          [204, 7, 20, ROSE], [214, 7, 24, MAUVE], [224, 7, 20, BLUSH], [238, 16, 10, NUDE],
          [262, 9, 28, CREAM], [276, 9, 22, GOLD], [294, 7, 20, ROSE], [304, 7, 24, BLUSH],
          [314, 7, 20, MAUVE], [330, 18, 12, NUDE],
        ]} />
        <rect x="196" y="190" width="160" height="5" rx="1.5" fill="#d8c2b0" />
        <Products y={190} items={[
          [202, 18, 12, BLUSH], [226, 8, 26, NUDE], [238, 8, 30, CREAM], [254, 7, 20, ROSE],
          [264, 7, 20, MAUVE], [282, 16, 10, GOLD], [304, 9, 26, BLUSH], [318, 9, 22, ROSE],
          [334, 7, 20, NUDE], [344, 7, 24, MAUVE],
        ]} />
      </g>

      {/* a little shelf at the far left edge */}
      <g filter="url(#bd-soft)" opacity="0.45">
        <rect x="0" y="150" width="18" height="4" fill="#d8c2b0" />
        <Products y={150} items={[[3, 6, 18, BLUSH], [11, 6, 22, ROSE]]} />
      </g>
    </svg>
  )
}
