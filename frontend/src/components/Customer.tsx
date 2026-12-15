// The customer at the counter: Kenney "Modular Characters" parts (CC0), layered.
// Which parts come from the server (Round.look); this file only places them.
import type { Look, Mood } from '../api'
import { MOOD_LABEL } from './labels'

const BASE = '/assets/kenney/modular-characters'

// Mouth per mood. Waiting (no reaction yet) is the straight mouth.
const MOUTH: Record<Mood | 'waiting', string> = {
  waiting: 'straight',
  delighted: 'teethUpper',
  pleased: 'glad',
  unsure: 'straight',
  disappointed: 'sad',
}

export function EmotionIcon({ mood }: { mood: Mood }) {
  // Hand-drawn SVG, one per mood.
  const ink = '#2b2622'
  return (
    <svg className={`emotion emotion-${mood}`} viewBox="0 0 48 48" width="48" height="48"
      role="img" aria-label={MOOD_LABEL[mood]}>
      <circle cx="24" cy="24" r="21" fill="#fffdfa" stroke={ink} strokeWidth="2" />
      {mood === 'delighted' && (
        <path d="M24 35 C14 28 11 23 13 18 C15 13 21 13 24 18 C27 13 33 13 35 18 C37 23 34 28 24 35 Z"
          fill="#c8473d" stroke={ink} strokeWidth="1.6" strokeLinejoin="round" />
      )}
      {mood === 'pleased' && (
        <>
          <path d="M24 11 L26.5 21.5 L37 24 L26.5 26.5 L24 37 L21.5 26.5 L11 24 L21.5 21.5 Z"
            fill="#e2b33c" stroke={ink} strokeWidth="1.6" strokeLinejoin="round" />
        </>
      )}
      {mood === 'unsure' && (
        <>
          <circle cx="15" cy="25" r="2.6" fill={ink} />
          <circle cx="24" cy="25" r="2.6" fill={ink} />
          <circle cx="33" cy="25" r="2.6" fill={ink} />
        </>
      )}
      {mood === 'disappointed' && (
        <>
          <path d="M14 22 C14 17 19 15 22 17 C24 13 31 13 32 18 C36 18 37 23 33 24 L16 24 C14 24 14 23 14 22 Z"
            fill="#9aa3ad" stroke={ink} strokeWidth="1.6" strokeLinejoin="round" />
          <path d="M19 28 L17 33 M25 28 L23 33 M31 28 L29 33" stroke="#4d6f94" strokeWidth="2"
            strokeLinecap="round" />
        </>
      )}
    </svg>
  )
}

export default function Customer({ look, mood }: { look: Look; mood: Mood | null }) {
  const mouth = MOUTH[mood ?? 'waiting']
  const part = (src: string, x: number, y: number, cls = '') => (
    <img src={`${BASE}/${src}.png`} alt="" className={`part ${cls}`}
      style={{ left: x, top: y }} draggable={false} />
  )
  return (
    <div className={`customer ${mood ? `react-${mood}` : ''}`} role="img" aria-label="손님">
      <div className="bob">
        <div className="rig">
          {part(`skin/${look.skin}_neck`, 110, 205)}
          {part(`shirts/${look.shirt}Shirt1`, 110, 225)}
          {part(`skin/${look.skin}_head`, 110, 50)}
          {part(`eyes/eye${look.eyes}_large`, 82, 118)}
          {part(`eyes/eye${look.eyes}_large`, 138, 118)}
          {part(`brows/${look.hair_color}Brow2`, 82, 100)}
          {part(`brows/${look.hair_color}Brow2`, 138, 100, 'mirror')}
          {part(`nose/${look.skin}Nose2`, 110, 140)}
          {part(`mouth/mouth_${mouth}`, 110, 170)}
          {part(`hair/${look.hair_color}${look.hair_style}`, 110, 28)}
        </div>
      </div>
      {mood && (
        <div className="emotion-wrap">
          <EmotionIcon mood={mood} />
        </div>
      )}
    </div>
  )
}
