import { useEffect, useRef, useState } from 'react'
import { api, ApiError } from './api'
import type { Config, DayJournal, DaySummary, PlayRecord, RestartPlan, RestartScope, Result, Round } from './api'
import {
  currentRoundId, isFirstVisit, loadJournal, loadRecords, markGuideSeen, playerId, rememberScreen,
  saveJournal, saveRecords, setCurrentRoundId, wasInGame,
} from './storage'
import Background from './components/Background'
import ConfirmDialog from './components/ConfirmDialog'
import Customer from './components/Customer'
import HowToPlay from './components/HowToPlay'
import CounterBackdrop from './components/CounterBackdrop'
import WaitNote from './components/WaitNote'
import DayClose from './components/DayClose'
import { FoldedNote } from './components/ManagerNote'
import ResultView from './components/ResultView'
import Shelf from './components/Shelf'
import StartScreen from './components/StartScreen'
import Tester from './components/Tester'
import TopBar from './components/TopBar'
import { deciderName } from './components/labels'

const LOST_MESSAGE = '판이 끊겼어요. 새 판을 시작해 주세요'

// start: the start screen; play: a customer at the counter (or the empty counter);
// result: the screen after a recommendation; closing: the end-of-day settlement.
type View = 'start' | 'play' | 'result' | 'closing'

// Who asked for a restart: the start screen's "처음부터 하기" or the top bar.
type PendingRestart = { plan: RestartPlan; from: 'start' | 'topbar' }

function coachNote(config: Config | null) {
  if (config === null) return ''
  if (config.coach_method !== 'ai') return '점장: 단순 코치'
  return config.ai?.ready ? `점장: AI · ${config.ai.note}` : '점장: AI (설정 없음, 단순 코치가 대신 정함)'
}

// SPEC 18.11: the journal of a closed day is asked for once. The key is the day and the
// seeds of that day's rounds (the server's summary says which rounds belong to the day).
function journalKey(summary: DaySummary, records: PlayRecord[]): string | null {
  const seedOf = new Map(records.map((r) => [r.round, r.seed]))
  const seeds = summary.rounds.map((r) => seedOf.get(r.round))
  if (seeds.some((s) => s === undefined)) return null
  return `${summary.day}:${seeds.join(',')}`
}

// One request per key even if the screen asks twice at once (e.g. React StrictMode).
const journalRequests = new Map<string, Promise<DayJournal>>()

function requestJournal(key: string, records: PlayRecord[], day: number): Promise<DayJournal> {
  let p = journalRequests.get(key)
  if (!p) {
    p = api.dayJournal(records, day).then((j) => {
      saveJournal(key, j)   // kept in the browser: a reload shows it without asking again
      return j
    })
    journalRequests.set(key, p)
    p.catch(() => journalRequests.delete(key))  // a failed request may be tried again later
  }
  return p
}

type JournalState = { journal: DayJournal | null; failed: boolean }

function span(rounds: number[]) {
  return rounds.length === 1 ? `${rounds[0]}판` : `${rounds[0]}~${rounds[rounds.length - 1]}판`
}

// The confirmation text for a restart plan from the server (display only).
function restartLines(plan: RestartPlan, openRound: boolean): string[] {
  const lines: string[] = []
  const removed = plan.removed_rounds
  if (plan.scope === 'all') {
    lines.push(removed.length
      ? `이 브라우저의 기록 ${removed.length}판(${span(removed)})을 모두 지웁니다.`
        + (removed.length >= 10 ? ' 마감해 확정된 날의 기록도 지워집니다.' : '')
      : '지울 기록이 없습니다.')
    if (openRound) lines.push('지금 응대 중인 손님도 지웁니다.')
    lines.push('지운 기록은 되돌릴 수 없어요. 시작 화면으로 돌아갑니다.')
    return lines
  }
  lines.push(removed.length
    ? `${plan.restart_day}일차에 진행한 ${removed.length}판(${span(removed)})을 지웁니다.`
    : `${plan.restart_day}일차에 끝낸 판이 없어 지울 기록이 없습니다.`)
  if (openRound) lines.push('지금 응대 중인 손님도 지웁니다.')
  lines.push(plan.confirmed_days > 0
    ? `마감해 확정된 ${plan.confirmed_days === 1 ? '1일차' : `1~${plan.confirmed_days}일차`} 기록(${plan.kept_rounds.length}판)은 그대로 남고, 점장은 그 기록만 보고 손님을 보냅니다.`
    : '아직 마감해 확정된 날은 없습니다.')
  lines.push(`${plan.restart_day}일차 1번 손님부터 다시 시작합니다.`)
  return lines
}

function freshStartLines(plan: RestartPlan, openRound: boolean): string[] {
  const removed = plan.removed_rounds
  const lines = ['지금까지 기록이 모두 지워져요.']
  if (removed.length) {
    lines.push(`지워지는 기록: ${removed.length}판(${span(removed)})`
      + (removed.length >= 10 ? ', 마감해 확정된 날 포함.' : '.'))
  }
  if (openRound) lines.push('지금 응대 중인 손님도 지워집니다.')
  lines.push('1일차 1번 손님부터 시작합니다.')
  return lines
}

function QuestionPips({ left, max }: { left: number; max: number }) {
  return (
    <span className="pips" aria-label={`남은 질문 ${left}개`}>
      {Array.from({ length: max }, (_, i) => (
        <span key={i} className={i < left ? 'pip on' : 'pip'} aria-hidden="true" />
      ))}
    </span>
  )
}

export default function App() {
  const [config, setConfig] = useState<Config | null>(null)
  const [records, setRecords] = useState<PlayRecord[]>([])
  const [round, setRound] = useState<Round | null>(null)
  const [result, setResult] = useState<Result | null>(null)
  const [selected, setSelected] = useState<string | null>(null)
  const [summary, setSummary] = useState<DaySummary | null>(null)
  const [journals, setJournals] = useState<Record<string, JournalState>>({})  // asked this visit
  // A reload inside the game stays in the game (SPEC 18.8); a new visit opens the start screen.
  const [view, setView] = useState<View>(() => (wasInGame() ? 'play' : 'start'))
  const [pendingRestart, setPendingRestart] = useState<PendingRestart | null>(null)
  const [howTo, setHowTo] = useState(() => !wasInGame() && isFirstVisit())  // "게임 방법" window
  const [lost, setLost] = useState(false)
  const [ready, setReady] = useState(false)
  const [busy, setBusy] = useState(false)
  const [waitingNext, setWaitingNext] = useState(false)  // the next customer is being picked
  const acting = useRef(false)  // one request at a time, even before `busy` re-renders
  const [error, setError] = useState<string | null>(null)

  async function run(action: () => Promise<void>) {
    if (acting.current) return
    acting.current = true
    setBusy(true)
    setError(null)
    try {
      await action()
    } catch (e) {
      if (e instanceof ApiError && e.status === 404 && round !== null) {
        roundLost()
      } else {
        setError(e instanceof Error ? e.message : String(e))
      }
    } finally {
      acting.current = false
      setBusy(false)
    }
  }

  // The server no longer has the open round (e.g. it restarted).
  function roundLost() {
    setCurrentRoundId(null)
    setRound(null)
    setResult(null)
    setSelected(null)
    setView((v) => (v === 'start' ? v : 'play'))
    setLost(true)
  }

  useEffect(() => { if (howTo) markGuideSeen() }, [howTo])

  useEffect(() => {
    rememberScreen(view === 'start' ? 'start' : 'game')
  }, [view])

  useEffect(() => {
    const loaded = loadRecords()
    if (loaded === null) {
      setError('저장된 기록을 읽을 수 없어 새로 시작합니다 (원래 값은 따로 보관했습니다).')
    }
    const recs = loaded ?? []
    setRecords(recs)
    ;(async () => {
      try {
        setConfig(await api.config())
        const id = currentRoundId()
        let open: Round | null = null
        if (id) {
          try {
            open = await api.getRound(id)
            setRound(open)
          } catch (e) {
            if (e instanceof ApiError && e.status === 404) roundLost()
            else throw e
          }
        }
        const s = await api.daySummary(recs, open?.day.day)
        setSummary(s)
        if (open === null && s.closed) setView((v) => (v === 'start' ? v : 'closing'))
      } catch (e) {
        setError(e instanceof Error ? e.message : String(e))
      } finally {
        setReady(true)
      }
    })()
  }, [])

  // SPEC 18.11: the journal of the closed day on the settlement screen. A journal kept in
  // the browser is shown as is; otherwise it is asked for once.
  const dayKey = view === 'closing' && summary?.closed ? journalKey(summary, records) : null
  const storedJournal = dayKey === null ? null : loadJournal(dayKey)
  useEffect(() => {
    if (dayKey === null || storedJournal !== null || !summary) return
    let live = true
    requestJournal(dayKey, records, summary.day).then(
      (j) => { if (live) setJournals((m) => ({ ...m, [dayKey]: { journal: j, failed: false } })) },
      () => { if (live) setJournals((m) => ({ ...m, [dayKey]: { journal: null, failed: true } })) },
    )
    return () => { live = false }
  }, [dayKey, storedJournal, summary, records])

  async function begin(history: PlayRecord[]) {
    const r = await api.newRound(playerId(), history)
    setCurrentRoundId(r.round_id)
    setRound(r)
    setResult(null)
    setSelected(null)
    setLost(false)
    setView('play')
    setSummary(await api.daySummary(history, r.day.day))
  }

  const startNext = () =>
    run(async () => {
      setWaitingNext(true)
      try {
        await begin(records)
      } finally {
        setWaitingNext(false)
      }
    })

  const ask = (question: string) =>
    run(async () => {
      if (!round) return
      const a = await api.ask(round.round_id, question)
      setRound({ ...round, asked: [...round.asked, { question: a.question, answer: a.answer }] })
    })

  const recommend = () =>
    run(async () => {
      if (!round || !selected) return
      const res = await api.recommend(round.round_id, selected)
      const next = [...records, res.record]
      saveRecords(next)
      setRecords(next)
      setCurrentRoundId(null)
      setResult(res)
      setView('result')
      setSummary(await api.daySummary(next, res.stage.day))
    })

  // Restart (SPEC 18.8): ask the server which rounds stay, show it, act only on confirm.
  const askRestart = (scope: RestartScope, from: 'start' | 'topbar' = 'topbar') =>
    run(async () => {
      setPendingRestart({ plan: await api.restartPlan(scope, records), from })
    })

  // Keep only the listed rounds and drop the open round on the server.
  async function keepOnly(plan: RestartPlan): Promise<PlayRecord[]> {
    const keep = new Set(plan.kept_rounds)
    const kept = records.filter((r) => keep.has(r.round))
    saveRecords(kept)
    setRecords(kept)
    const openId = currentRoundId()
    setCurrentRoundId(null)
    if (openId) {
      try {
        await api.abandon(openId)
      } catch (e) {
        if (!(e instanceof ApiError && e.status === 404)) throw e  // already gone: fine
      }
    }
    setRound(null)
    setResult(null)
    setSelected(null)
    setLost(false)
    return kept
  }

  const confirmRestart = () =>
    run(async () => {
      if (!pendingRestart) return
      const { plan, from } = pendingRestart
      const kept = await keepOnly(plan)
      setPendingRestart(null)
      if (plan.scope === 'all' && from === 'topbar') {
        // "처음부터 다시하기" in the game: everything goes, back to the start screen.
        setSummary(await api.daySummary(kept))
        setView('start')
      } else {
        await begin(kept)  // today again, or "처음부터 하기" on the start screen
      }
    })

  // Start screen buttons.
  const hasProgress = records.length > 0 || currentRoundId() !== null
  const startFresh = () => {
    if (hasProgress) askRestart('all', 'start')
    else run(() => begin([]))
  }
  const continueGame = () =>
    run(async () => {
      if (round && currentRoundId() === round.round_id) setView('play')  // the open customer
      else if (summary?.closed) setView('closing')                        // a closed day
      else await begin(records)                                           // the next customer
    })
  let continueLabel: string | null = null
  if (round && currentRoundId() === round.round_id) {
    continueLabel = `${round.day.day}일차 ${round.day.customer_no}번째 손님`
  } else if (summary && records.length > 0) {
    const f = summary.following_round
    continueLabel = summary.closed ? `${summary.day}일차 마감 정산부터` : `${f.day}일차 ${f.customer_no}번째 손님`
  }

  const guide = howTo && <HowToPlay onClose={() => setHowTo(false)} />

  const openRound = round !== null && view === 'play'
  const askedQuestions = new Set(round?.asked.map((a) => a.question) ?? [])
  const questionsLeft = round ? round.max_questions - round.asked.length : 0
  const selectedCard = round?.shelf.find((c) => c.shade_id === selected) ?? null

  let dayLabel = ''
  if (view === 'closing' && summary) dayLabel = `${summary.day}일차 마감`
  else if (view === 'result' && result) {
    dayLabel = `${result.stage.day}일차 · 손님 ${result.stage.customer_no}/${result.stage.customers_per_day} 결과`
  } else if (round) dayLabel = `${round.day.day}일차 · 손님 ${round.day.customer_no}/${round.day.customers_per_day}`
  else if (summary) {
    const f = summary.following_round
    dayLabel = `${f.day}일차 · 손님 ${f.customer_no}/${summary.customers_per_day} 대기`
  }

  const lastLine = round && round.asked.length > 0
    ? round.asked[round.asked.length - 1].answer
    : round?.first_words

  const dialog = pendingRestart && (
    <ConfirmDialog
      title={pendingRestart.from === 'start' ? '처음부터 하기'
        : pendingRestart.plan.scope === 'all' ? '처음부터 다시하기' : '오늘 다시하기'}
      lines={pendingRestart.from === 'start'
        ? freshStartLines(pendingRestart.plan, currentRoundId() !== null)
        : restartLines(pendingRestart.plan, currentRoundId() !== null)}
      confirmLabel={pendingRestart.from === 'start' ? '지우고 1일차부터'
        : pendingRestart.plan.scope === 'all' ? '모두 지우기' : `${pendingRestart.plan.restart_day}일차 다시 시작`}
      danger={pendingRestart.plan.scope === 'all'}
      busy={busy}
      onConfirm={confirmRestart}
      onCancel={() => setPendingRestart(null)}
    />
  )

  if (view === 'start') {
    return (
      <>
        <StartScreen canContinue={ready && hasProgress} continueLabel={continueLabel}
          busy={busy || !ready} onFresh={startFresh} onContinue={continueGame}
          onHowTo={() => setHowTo(true)} />
        {error && <p className="start-error">오류: {error}</p>}
        {dialog}
        {guide}
      </>
    )
  }

  return (
    <>
      <Background />
      <WaitNote show={waitingNext} />
      <div className={view === 'result' ? 'app on-result' : 'app'}>
        <TopBar
          dayLabel={dayLabel}
          sales={summary?.sales_units ?? null}
          satisfaction={summary?.satisfaction_avg ?? null}
          maxStars={summary?.max_stars ?? 3}
          difficulty={openRound && round ? round.difficulty : null}
          coachNote={coachNote(config)}
          onRestartDay={() => askRestart('day')}
          onRestartAll={() => askRestart('all')}
          onStartScreen={() => setView('start')}
          onHowTo={() => setHowTo(true)}
          restartDisabled={busy || !ready}
        />
        {config?.ai && !config.ai.ready && <p className="banner error">{config.ai.note}</p>}
        {error && <p className="banner error">오류: {error}</p>}

        {view === 'closing' && summary && (
          <DayClose summary={summary}
            journal={storedJournal ?? (dayKey ? journals[dayKey]?.journal ?? null : null)}
            journalFailed={storedJournal === null && dayKey !== null && (journals[dayKey]?.failed ?? false)}
            onNextDay={startNext} busy={busy} waiting={waitingNext} />
        )}

        {view === 'result' && result && round && (
          <ResultView result={result} shelf={round.shelf} look={round.look} busy={busy} waiting={waitingNext}
            onNext={startNext} onClose={() => setView('closing')} />
        )}

        {view === 'play' && round === null && (
          <section className="idle">
            {lost && <p className="error">{LOST_MESSAGE}</p>}
            <p>카운터가 비어 있어요. 손님을 맞이해 볼까요?</p>
            <div className="idle-next">
              <button type="button" className="btn-primary" onClick={startNext} disabled={busy || !ready}
                aria-busy={waitingNext}>
                {lost ? '새 판 시작' : records.length > 0 ? '다음 손님 맞이하기' : '첫 손님 맞이하기'}
              </button>
            </div>
          </section>
        )}

        {openRound && round && (
          <>
            <div className="desk-row">
              <FoldedNote />
            </div>

            <div className="store">
              <section className="counter" aria-label="카운터">
                <div className="counter-scene">
                  <CounterBackdrop />
                  <Customer key={round.round_id} look={round.look} mood={null} />
                  <div className="bubble" aria-live="polite">{lastLine}</div>
                  <div className="counter-top" aria-hidden="true" />
                </div>
                {round.hint && <p className="hint-tag">힌트 · {round.hint}</p>}

                <ol className="talk">
                  <li className="talk-customer"><span className="who">손님</span>{round.first_words}</li>
                  {round.asked.map((qa) => (
                    <li key={qa.question} className="talk-pair">
                      <div className="talk-me"><span className="who">나</span>{qa.question}</div>
                      <div className="talk-customer"><span className="who">손님</span>{qa.answer}</div>
                    </li>
                  ))}
                </ol>

                <div className="ask">
                  <div className="ask-head">
                    <span className="ask-title">질문하기</span>
                    <span className="ask-left">남은 질문 <QuestionPips left={questionsLeft} max={round.max_questions} /></span>
                  </div>
                  <div className="ask-buttons">
                    {round.questions.map((q) => (
                      <button type="button" key={q} className="ask-btn" onClick={() => ask(q)}
                        disabled={busy || askedQuestions.has(q) || questionsLeft <= 0}>
                        {q}
                      </button>
                    ))}
                  </div>
                </div>
              </section>

              <Shelf cards={round.shelf} selected={selected} done={false} correctIds={[]}
                pickedId={null} disabled={busy} onPick={setSelected} />

              <Tester card={selectedCard}>
                <button type="button" className="btn-primary wide" onClick={recommend}
                  disabled={busy || selected === null}>
                  이 색으로 추천하기
                </button>
              </Tester>
            </div>
          </>
        )}

        {/* The result screen fits one laptop screen; the history list stays on the other screens. */}
        {view !== 'result' && (
        <details className="history">
          <summary>지난 판 기록 (이 브라우저에 저장, {records.length}판)</summary>
          {records.length === 0 ? <p className="muted">아직 끝난 판이 없습니다.</p> : (
            <table>
              <thead>
                <tr>
                  <th>판</th><th>손님 유형</th><th>난이도</th><th>힌트</th><th>점수</th>
                  <th>정답</th><th>어긴 조건</th><th>정한 쪽</th><th>이유</th>
                </tr>
              </thead>
              <tbody>
                {[...records].reverse().map((h) => (
                  <tr key={h.round}>
                    <td>{h.round}</td>
                    <td>{h.settings.customer_type}</td>
                    <td>{h.settings.difficulty}</td>
                    <td>{h.settings.hint ? '예' : '아니요'}</td>
                    <td>{h.score.total} ({h.score.recommendation}+{h.score.questions})</td>
                    <td>{h.is_correct ? 'O' : 'X'}</td>
                    <td>{h.violated_conditions.join(', ') || '없음'}</td>
                    <td>{deciderName(h.decision.decider)}</td>
                    <td>{h.decision.reason}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </details>
        )}
        {view !== 'result' && (
          <footer className="credits">
            손님 그림: Kenney “Modular Characters” (CC0) · 글꼴: Pretendard (SIL OFL 1.1)
          </footer>
        )}
      </div>

      {dialog}
      {guide}
    </>
  )
}
