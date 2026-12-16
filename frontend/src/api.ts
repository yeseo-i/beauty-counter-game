// Calls to the backend (through /api). No game rules here.

export type Settings = {
  customer_type: string
  difficulty: string
  hint: boolean
  level_up: boolean
}

export type Decision = {
  decided_by: string
  target_weakness: string
  reason: string
  fallback_reason: string | null  // why the rule coach decided in place of the AI coach
}

// /api/config. `ai` is present only when the server runs the AI coach (COACH_METHOD=ai).
export type Config = {
  coach_method: string
  ai?: { ready: boolean; note: string }
}

export type Card = {
  shade_id: string
  hex: string
  labels: Record<string, string>
  brand: string
  product_name: string
  shade_name: string
}

export type QA = { question: string; answer: string }

// SPEC 18 (presentation only). Computed by the server; the screen only shows it.
export type DayPosition = { day: number; customer_no: number; customers_per_day: number }

// Picture part names (files under public/assets/kenney/modular-characters).
// Drawn from (seed, round) only, never from the customer type (SPEC 18.5).
export type Look = {
  skin: string
  hair_color: string
  hair_style: string
  eyes: string
  shirt: string
}

export type Mood = 'delighted' | 'pleased' | 'unsure' | 'disappointed'

export type Stage = DayPosition & {
  closes_day: boolean
  stars: number
  max_stars: number
  sales_units: number
  reaction: { mood: Mood; line: string }
}

// SPEC 18.7: one line per question asked, then one per hidden condition not asked.
export type QuestionFeedback = {
  question: string | null
  kind: 'found' | 'repeat' | 'unrelated' | 'missed'
  condition: string | null
  text: string
  topic: string            // condition name, or the unrelated question's short name
  value: string | null     // what was learned (found / repeat), else null
}

// SPEC 18.8: which finished rounds the browser keeps after a restart (the server only plans).
export type RestartScope = 'day' | 'all'
export type RestartPlan = {
  scope: RestartScope
  kept_rounds: number[]
  removed_rounds: number[]
  confirmed_days: number
  restart_day: number
  following_round: { round: number; day: number; customer_no: number }
}

export type DayRound = {
  round: number
  customer_no: number
  total: number
  stars: number
  sales_units: number
  is_correct: boolean
  mistake_conditions: string[]
  customer_type: string
  difficulty: string
  decided_by: string
  target_weakness: string
  reason: string
  fallback_reason: string | null
}

export type DaySummary = {
  day: number
  customers_per_day: number
  customers_done: number
  closed: boolean
  sales_units: number
  stars_total: number
  max_stars: number
  satisfaction_avg: number | null
  score_avg: number | null
  correct_count: number
  frequent_mistakes: { condition: string; count: number }[]
  rounds: DayRound[]
  following_round: { round: number; day: number; customer_no: number }
}

// SPEC 18.11: the manager's journal of a closed day (written by the server, AI or code).
export type DayJournal = {
  day: number
  text: string
  by: 'ai' | 'auto'
  signature: string               // "AI 점장" or "점장 메모(자동)"
  fallback_reason: string | null
}

// While a round is open the server sends only difficulty and the hint (SPEC 14.3).
export type Round = {
  round_id: string
  round: number
  first_words: string
  hint: string | null
  hint_on: boolean
  difficulty: string
  questions: string[]
  max_questions: number
  asked: QA[]
  shelf: Card[]
  day: DayPosition
  look: Look
}

export type CoachMemo = { round: number; settings: Settings; decision: Decision }

export type Score = { recommendation: number; questions: number; total: number }

// A finished round as the server wrote it (SPEC 14.1). The browser keeps these in
// localStorage and sends them back unchanged with every new-round request.
export type PlayRecord = {
  round: number
  seed: number
  settings: Settings
  decision: { decider: string; target_weakness: string; reason: string }
  is_correct: boolean
  violated_conditions: string[]
  score: Score
  [key: string]: unknown
}

export type Result = {
  round_id: string
  round: number
  recommended_shade_id: string
  is_correct: boolean
  score: Score
  asked_conditions: string[]
  violated_conditions: string[]
  mistake_conditions: string[]
  correct_shade_ids: string[]
  customer: { type: string; conditions: Record<string, string>; first_words_condition: string }
  coach_memo: CoachMemo  // why this round was set this way (shown after the result)
  stage: Stage           // SPEC 18: sales, stars, the customer's reaction
  question_feedback: QuestionFeedback[]
  record: PlayRecord
}

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(path, {
    method,
    headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  const data = await res.json().catch(() => null)
  if (!res.ok) {
    const detail = data && typeof data.detail === 'string' ? data.detail : res.statusText
    throw new ApiError(res.status, `${res.status}: ${detail}`)
  }
  return data as T
}

const enc = encodeURIComponent

export const api = {
  config: () => call<Config>('GET', '/api/config'),
  newRound: (player_id: string, history: PlayRecord[]) =>
    call<Round>('POST', '/api/round/new', { player_id, history }),
  getRound: (id: string) => call<Round>('GET', `/api/round/${enc(id)}`),
  ask: (id: string, question: string) =>
    call<{ round_id: string; question: string; answer: string; questions_left: number }>(
      'POST', `/api/round/${enc(id)}/ask`, { question }),
  recommend: (id: string, shade_id: string) =>
    call<Result>('POST', `/api/round/${enc(id)}/recommend`, { shade_id }),
  abandon: (id: string) => call<null>('DELETE', `/api/round/${enc(id)}`),
  restartPlan: (scope: RestartScope, history: PlayRecord[]) =>
    call<RestartPlan>('POST', '/api/restart/plan', { scope, history }),
  daySummary: (history: PlayRecord[], day?: number) =>
    call<DaySummary>('POST', '/api/day/summary', day === undefined ? { history } : { history, day }),
  dayJournal: (history: PlayRecord[], day: number) =>
    call<DayJournal>('POST', '/api/day/journal', { history, day }),
}
