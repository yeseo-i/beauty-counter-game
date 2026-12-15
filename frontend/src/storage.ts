// The browser's own storage (localStorage): player id, finished rounds, open round id.
import type { PlayRecord } from './api'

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

// Which screen this tab was on: a reload goes back to the game, a new visit (new tab)
// starts at the start screen. sessionStorage lives as long as the tab.
const KEY_SCREEN = 'beautyCounter.screen'

export function wasInGame(): boolean {
  return sessionStorage.getItem(KEY_SCREEN) === 'game'
}

export function rememberScreen(screen: 'start' | 'game') {
  sessionStorage.setItem(KEY_SCREEN, screen)
}
