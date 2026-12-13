// Calls to the backend (through the Vite proxy /api). No game rules here.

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

export type Result = {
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
}

export type Summary = {
  round: number
  seed: number
  settings: Settings
  decision: Decision
  first_words: string
  questions: string[]
  recommended_shade_id: string
  is_correct: boolean
  violated_conditions: string[]
  score: Score
}

export type History = {
  coach_method: string
  conditions: string[]
  finished: Summary[]
  current: Round | null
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
    throw new Error(`${res.status}: ${detail}`)
  }
  return data as T
}

export const api = {
  history: () => call<History>('GET', '/api/history'),
  newRound: () => call<Round>('POST', '/api/round/new'),
  ask: (round: number, question: string) =>
    call<{ round: number; question: string; answer: string; questions_left: number }>(
      'POST', `/api/round/${round}/ask`, { question }),
  recommend: (round: number, shade_id: string) =>
    call<Result>('POST', `/api/round/${round}/recommend`, { shade_id }),
}
