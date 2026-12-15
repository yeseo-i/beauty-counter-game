// The start screen's shop front, drawn here as pixel art: every shape is a rectangle on
// a 192 x 160 grid (the shop above, a wide sidewalk in front for the buttons), scaled up with crisp edges. No outside pictures, no brands.
// The shop name is not drawn here; StartScreen writes it on the sign in a pixel font.

type Px = [number, number, number, number, string] // x, y, w, h, colour

const C = {
  wall: '#fdf3e6',
  trim: '#c98f7f',
  trimDark: '#a8695c',
  sign: '#b5685e',
  signEdge: '#8f4c45',
  glass: '#fff8ee',
  glassBack: '#fbe9dc',
  shelf: '#d9b39b',
  stripeA: '#f2a48e',
  stripeB: '#fff3e3',
  door: '#e9a18f',
  pot: '#d0805f',
  leaf: '#8fb38a',
  leafDark: '#6f9a6c',
  pole: '#6f5b57',
  lampGlow: '#fff0c2',
  walk: '#e3cdb6',
  walkLine: '#d7bea5',
  curb: '#cfb197',
  cloud: '#fff6ea',
  far: '#e7b8ab',
  farDark: '#dba79b',
  sun: '#fff4d6',
  sunHalo: '#fde3b8',
  caseDark: '#5a3d3a',
}

// Sunset sky, top to bottom, in 12-pixel bands.
const SKY = ['#e9b3a6', '#f0bfa9', '#f5cbad', '#f8d6b3', '#fae0bb', '#fce9c6', '#fdf0d2']
// Generic lipstick tip colours for the window display.
const TIPS = ['#c9545a', '#e07a6f', '#b04a5e', '#e8957f', '#9e3b4a', '#d9686b']

function disc(cx: number, cy: number, r: number, color: string): Px[] {
  const out: Px[] = []
  for (let dy = -r; dy <= r; dy++) {
    const half = Math.floor(Math.sqrt(r * r - dy * dy))
    out.push([cx - half, cy + dy, half * 2 + 1, 1, color])
  }
  return out
}

function cloud(x: number, y: number): Px[] {
  return [[x + 4, y, 10, 2, C.cloud], [x, y + 2, 22, 3, C.cloud], [x + 6, y + 5, 12, 1, C.cloud]]
}

// One shop window with two shelves of lipsticks, compacts and bottles.
function shopWindow(x: number, y: number, seedShift: number): Px[] {
  const w = 44, h = 36
  const out: Px[] = [
    [x - 2, y - 2, w + 4, h + 4, C.trim],
    [x, y, w, h, C.glassBack],
    [x, y, w, 2, C.glass],
    [x - 3, y + h + 2, w + 6, 2, C.trimDark], // sill
  ]
  const shelves = [y + 13, y + 27]
  shelves.forEach((sy, row) => {
    out.push([x + 2, sy, w - 4, 2, C.shelf])
    for (let i = 0; i < 6; i++) {
      const ix = x + 4 + i * 7
      const kind = (i + row + seedShift) % 3
      if (kind === 0) {
        // lipstick: case + coloured tip
        out.push([ix, sy - 5, 3, 5, C.caseDark])
        out.push([ix, sy - 8, 3, 3, TIPS[(i + row * 2 + seedShift) % TIPS.length]])
      } else if (kind === 1) {
        // compact
        out.push([ix - 1, sy - 2, 5, 2, C.trim])
        out.push([ix - 1, sy - 3, 5, 1, '#f6d2c2'])
      } else {
        // bottle
        out.push([ix, sy - 6, 3, 6, '#f3c3b3'])
        out.push([ix + 1, sy - 8, 1, 2, C.caseDark])
      }
    }
  })
  return out
}

function plant(x: number): Px[] {
  return [
    [x + 1, 72, 4, 3, C.leafDark], [x - 1, 75, 8, 3, C.leaf], [x, 78, 6, 3, C.leafDark],
    [x - 1, 81, 8, 3, C.leaf],
    [x - 1, 84, 8, 2, C.trimDark], [x, 86, 6, 6, C.pot],
  ]
}

function scene(): Px[] {
  const out: Px[] = []
  SKY.forEach((c, i) => out.push([0, i * 12, 192, 12, c]))
  out.push(...disc(18, 38, 12, C.sunHalo), ...disc(18, 38, 9, C.sun))
  out.push(...cloud(6, 10), ...cloud(150, 16), ...cloud(166, 4))
  // distant buildings
  out.push([0, 54, 14, 42, C.far], [14, 62, 12, 34, C.farDark], [166, 58, 12, 38, C.farDark],
    [178, 50, 14, 46, C.far])
  for (let y = 58; y < 92; y += 8) out.push([3, y, 3, 3, '#f6d9c9'], [182, y - 4, 3, 3, '#f6d9c9'])
  // sidewalk in front of the shop (the start buttons stand on it)
  out.push([0, 96, 192, 64, C.walk], [0, 96, 192, 2, C.curb])
  for (let x = 8; x < 192; x += 16) out.push([x, 98, 1, 62, C.walkLine])
  for (let y = 108; y < 160; y += 12) out.push([0, y, 192, 1, C.walkLine])
  // sign on the roof (name written over it by StartScreen)
  out.push([60, 30, 3, 6, C.trimDark], [129, 30, 3, 6, C.trimDark])
  out.push([42, 4, 108, 28, C.signEdge], [44, 6, 104, 24, C.sign])
  // building
  out.push([26, 34, 140, 62, C.wall], [24, 34, 144, 4, C.trim], [26, 92, 140, 4, C.trim])
  // awning: stripes and a scalloped edge
  for (let x = 26, i = 0; x < 166; x += 4, i++) {
    const c = i % 2 ? C.stripeB : C.stripeA
    out.push([x, 38, 4, 8, c])
    if (i % 2 === 0) out.push([x, 46, 4, 1, c], [x + 1, 47, 2, 1, c])
  }
  out.push(...shopWindow(34, 52, 0), ...shopWindow(114, 52, 1))
  // door
  out.push([84, 50, 24, 42, C.trim], [86, 52, 20, 40, C.door], [95, 52, 2, 40, C.trimDark])
  out.push([88, 56, 6, 16, C.glass], [98, 56, 6, 16, C.glass])
  out.push([92, 76, 1, 4, C.caseDark], [99, 76, 1, 4, C.caseDark])
  out.push([82, 92, 28, 2, C.shelf])
  out.push(...plant(76), ...plant(110))
  // street lamp
  out.push([175, 46, 2, 50, C.pole], [172, 94, 8, 2, C.pole], [171, 40, 10, 3, C.pole],
    [173, 43, 6, 5, C.lampGlow], [172, 48, 8, 1, C.pole])
  return out
}

const PIXELS = scene()

export default function PixelShop() {
  return (
    <svg className="pixel-shop" viewBox="0 0 192 160" shapeRendering="crispEdges"
      preserveAspectRatio="xMidYMid meet" aria-hidden="true">
      {PIXELS.map(([x, y, w, h, c], i) => <rect key={i} x={x} y={y} width={w} height={h} fill={c} />)}
    </svg>
  )
}
