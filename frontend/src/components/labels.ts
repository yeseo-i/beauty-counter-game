// Display names only (no rules here).
import type { Card, Mood } from '../api'
export const DECIDER_NAMES: Record<string, string> = {
  start: '시작 설정',
  rule: '단순 코치',
  ai: 'AI 점장',
  fallback: '단순 코치(대체)',
  random: '무작위',
}

export const WEAKNESS_NAMES: Record<string, string> = {
  budget: '예산',
  brightness: '밝기',
  mood: '분위기',
  tone: '톤',
  none: '없음',
}

export function deciderName(d: string) {
  return DECIDER_NAMES[d] ?? d
}

export function weaknessName(w: string) {
  return WEAKNESS_NAMES[w] ?? w
}

export const MOOD_LABEL: Record<Mood, string> = {
  delighted: '아주 만족',
  pleased: '만족',
  unsure: '망설임',
  disappointed: '실망',
}

// Store labels in SPEC 2.1 order: tone, brightness, mood, budget.
const CONDITION_ORDER = ['톤', '밝기', '분위기', '예산']

export function labelsInOrder(card: Card): string[] {
  return CONDITION_ORDER.map((c) => card.labels[c]).filter(Boolean)
}
