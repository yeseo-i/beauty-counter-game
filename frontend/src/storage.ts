// The browser's own storage (localStorage): player id, finished rounds, open round id.
import type { DayJournal, PlayRecord } from './api'

const KEY_PLAYER = 'beautyCounter.playerId'
const KEY_RECORDS = 'beautyCounter.records'
const KEY_CURRENT = 'beautyCounter.currentRoundId'
const KEY_UNREADABLE = 'beautyCounter.records.unreadable'

function randomId(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID()
  }
  // randomUUID needs https or localhost; this fallback is only an identifier, not a secret.
  return Array.from({ length: 4 }, () => Math.random().toString(36).slice(2, 10)).join('-')
}

export function playerId(): string {
  let id = localStorage.getItem(KEY_PLAYER)
  if (!id) {
    id = randomId()
    localStorage.setItem(KEY_PLAYER, id)
  }
  return id
}

// Returns the stored records, or null if they could not be read. An unreadable value
// is copied to another key before anything new is written, so nothing is lost silently.
export function loadRecords(): PlayRecord[] | null {
  const raw = localStorage.getItem(KEY_RECORDS)
  if (raw === null) return []
  try {
    const parsed = JSON.parse(raw)
    if (Array.isArray(parsed)) return parsed as PlayRecord[]
  } catch {
    // fall through
  }
  localStorage.setItem(KEY_UNREADABLE, raw)
  localStorage.removeItem(KEY_RECORDS)
  return null
}

export function saveRecords(records: PlayRecord[]) {
  localStorage.setItem(KEY_RECORDS, JSON.stringify(records))
}

export function currentRoundId(): string | null {
  return localStorage.getItem(KEY_CURRENT)
}

export function setCurrentRoundId(id: string | null) {
  if (id === null) localStorage.removeItem(KEY_CURRENT)
  else localStorage.setItem(KEY_CURRENT, id)
}

// "게임 방법" opens by itself once, for someone new to this browser: not shown before and
// nothing played yet. Restarting from the beginning does not bring it back.
const KEY_GUIDE = 'beautyCounter.guideSeen'

export function isFirstVisit(): boolean {
  return [KEY_GUIDE, KEY_RECORDS, KEY_CURRENT].every((k) => localStorage.getItem(k) === null)
}

export function markGuideSeen() {
  localStorage.setItem(KEY_GUIDE, '1')
}

// SPEC 18.11: day journals already written, so a reload does not ask the server again.
// Keyed by the day and the seeds of that day's rounds: a day played again ("오늘 다시하기")
// has new rounds and so a new key.
const KEY_JOURNALS = 'beautyCounter.journals'
const MAX_JOURNALS = 60

function loadJournals(): Record<string, DayJournal> {
  try {
    const parsed = JSON.parse(localStorage.getItem(KEY_JOURNALS) ?? '{}')
    return parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? parsed : {}
  } catch {
    return {}
  }
}

export function loadJournal(key: string): DayJournal | null {
  return loadJournals()[key] ?? null
}

export function saveJournal(key: string, journal: DayJournal) {
  const all = loadJournals()
  delete all[key]
  all[key] = journal
  const keys = Object.keys(all)
  for (const old of keys.slice(0, Math.max(0, keys.length - MAX_JOURNALS))) delete all[old]
  localStorage.setItem(KEY_JOURNALS, JSON.stringify(all))
}

// Which screen this tab was on: a reload goes back to the game, a new visit (new tab)
// starts at the start screen. sessionStorage lives as long as the tab.
const KEY_SCREEN = 'beautyCounter.screen'

export function wasInGame(): boolean {
  return sessionStorage.getItem(KEY_SCREEN) === 'game'
}

export function rememberScreen(screen: 'start' | 'game') {
  sessionStorage.setItem(KEY_SCREEN, screen)
}
