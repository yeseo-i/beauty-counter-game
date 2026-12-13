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
}
