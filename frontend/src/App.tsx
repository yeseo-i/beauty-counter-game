import { useEffect, useState } from 'react'
import { api, ApiError } from './api'
import type { Card, CoachMemo, Config, PlayRecord, Result, Round } from './api'
import { currentRoundId, loadRecords, playerId, saveRecords, setCurrentRoundId } from './storage'

const DECIDER_NAMES: Record<string, string> = {
  start: '시작 설정',
  rule: '단순 코치',
  ai: 'AI 코치',
  fallback: '단순 코치(대체)',
  random: '무작위',
}
const LOST_MESSAGE = '판이 끊겼어요. 새 판을 시작해 주세요'

function yesNo(v: boolean) {
  return v ? '예' : '아니요'
}

function SettingsLine({ memo }: { memo: CoachMemo }) {
  const s = memo.settings
  if (memo.decision.decided_by === 'start') {
    return (
      <ul>
        <li>시작 설정</li>
        <li>손님 유형: {s.customer_type}</li>
        <li>난이도: {s.difficulty}</li>
        <li>힌트: {yesNo(s.hint)}</li>
      </ul>
    )
  }
  return (
    <ul>
      <li>손님 유형: {s.customer_type}</li>
      <li>난이도: {s.difficulty}{s.level_up ? ' (한 단계 올림)' : ''}</li>
      <li>힌트: {yesNo(s.hint)}</li>
      <li>연습할 약점: {memo.decision.target_weakness}</li>
      <li>정한 쪽: {DECIDER_NAMES[memo.decision.decided_by] ?? memo.decision.decided_by}</li>
      {memo.decision.fallback_reason && (
        <li>대체한 이유: {memo.decision.fallback_reason}</li>
      )}
      <li>이유: {memo.decision.reason}</li>
    </ul>
  )
}

function ShadeCard({ card, className, onClick, disabled }: {
  card: Card
  className: string
  onClick?: () => void
  disabled: boolean
}) {
  return (
    <button type="button" className={`card ${className}`} onClick={onClick} disabled={disabled}>
      <div className="chip" style={{ background: card.hex }} />
      <div className="labels">
        {Object.entries(card.labels).map(([cond, label]) => (
          <span className="label" key={cond}>{label}</span>
        ))}
      </div>
      <div>{card.brand}</div>
      <div className="muted">{card.product_name}</div>
      <div><b>{card.shade_name}</b></div>
    </button>
  )
}

export default function App() {
  const [config, setConfig] = useState<Config | null>(null)
  const [records, setRecords] = useState<PlayRecord[]>([])
  const [round, setRound] = useState<Round | null>(null)
  const [result, setResult] = useState<Result | null>(null)
  const [selected, setSelected] = useState<string | null>(null)
  const [lost, setLost] = useState(false)
  const [ready, setReady] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function run(action: () => Promise<void>) {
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
      setBusy(false)
    }
  }

  // The server no longer has the open round (e.g. it restarted).
  function roundLost() {
    setCurrentRoundId(null)
    setRound(null)
    setResult(null)
    setSelected(null)
    setLost(true)
  }

  useEffect(() => {
    const loaded = loadRecords()
    if (loaded === null) {
      setError('저장된 기록을 읽을 수 없어 새로 시작합니다 (원래 값은 따로 보관했습니다).')
    }
    setRecords(loaded ?? [])
    ;(async () => {
      try {
        setConfig(await api.config())
        const id = currentRoundId()
        if (id) {
          try {
            setRound(await api.getRound(id))
          } catch (e) {
            if (e instanceof ApiError && e.status === 404) roundLost()
            else throw e
          }
        }
      } catch (e) {
        setError(e instanceof Error ? e.message : String(e))
      } finally {
        setReady(true)
      }
    })()
  }, [])

  const startNext = () =>
    run(async () => {
      const r = await api.newRound(playerId(), records)
      setCurrentRoundId(r.round_id)
      setRound(r)
      setResult(null)
      setSelected(null)
      setLost(false)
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
    })

  const done = result !== null && round !== null && result.round_id === round.round_id
  const askedQuestions = new Set(round?.asked.map((a) => a.question) ?? [])
  const noQuestionsLeft = round !== null && round.asked.length >= round.max_questions

  function cardClass(card: Card) {
    if (done && result) {
      if (result.correct_shade_ids.includes(card.shade_id)) return 'correct'
      if (card.shade_id === result.recommended_shade_id) return 'picked-wrong'
      return ''
    }
    return card.shade_id === selected ? 'selected' : ''
  }

  return (
    <main>
      <h1>Beauty Counter Game</h1>
      <p className="muted">
        코치 방식: {config === null ? '…' : config.coach_method === 'ai' ? 'AI 코치' : '단순 코치'}
        {config?.ai?.ready && ` — ${config.ai.note}`}
      </p>
      {config?.ai && !config.ai.ready && <p className="error">{config.ai.note}</p>}
      {error && <p className="error">오류: {error}</p>}

      {round === null && (
        <section>
          {lost && <p className="error">{LOST_MESSAGE}</p>}
          <button type="button" onClick={startNext} disabled={busy || !ready}>
            {lost ? '새 판 시작' : records.length > 0 ? '다음 판' : '첫 판 시작'}
          </button>
        </section>
      )}

      {round && (
        <>
          <section>
            <h2>{round.round}판 — 난이도 {round.difficulty}, 힌트 {round.hint_on ? '있음' : '없음'}</h2>
            <p>손님: <span className="bubble">{round.first_words}</span></p>
            {round.hint && <p className="hint">힌트: {round.hint}</p>}
          </section>

          <section>
            <h2>질문 ({round.asked.length}/{round.max_questions})</h2>
            <div className="questions">
              {round.questions.map((q) => (
                <button type="button" key={q} onClick={() => ask(q)}
                  disabled={busy || done || askedQuestions.has(q) || noQuestionsLeft}>
                  {q}
                </button>
              ))}
            </div>
            <ol>
              {round.asked.map((qa) => (
                <li key={qa.question}>
                  <div>나: {qa.question}</div>
                  <div>손님: <span className="bubble">{qa.answer}</span></div>
                </li>
              ))}
            </ol>
          </section>

          <section>
            <h2>진열대</h2>
            <div className="shelf">
              {round.shelf.map((card) => (
                <ShadeCard key={card.shade_id} card={card}
                  className={cardClass(card)} disabled={busy || done}
                  onClick={() => setSelected(card.shade_id)} />
              ))}
            </div>
            {!done && (
              <p>
                <button type="button" onClick={recommend} disabled={busy || selected === null}>
                  고른 셰이드 추천하기
                </button>
              </p>
            )}
          </section>
        </>
      )}

      {done && result && (
        <>
          <section>
            <h2>결과: {result.score.total}점 {result.is_correct ? '(정답)' : '(오답)'}</h2>
            <table>
              <tbody>
                <tr><th>추천</th><td>{result.score.recommendation} / 60</td></tr>
                <tr><th>질문</th><td>{result.score.questions} / 40</td></tr>
                <tr><th>합계</th><td>{result.score.total} / 100</td></tr>
                <tr><th>어긴 조건</th><td>{result.violated_conditions.join(', ') || '없음'}</td></tr>
                <tr><th>물어본 조건</th><td>{result.asked_conditions.join(', ') || '없음'}</td></tr>
                <tr><th>실수로 센 조건</th><td>{result.mistake_conditions.join(', ') || '없음'}</td></tr>
                <tr>
                  <th>손님의 숨은 조건</th>
                  <td>
                    {result.customer.type} —{' '}
                    {Object.entries(result.customer.conditions).map(([c, v]) => `${c} ${v}`).join(', ')}
                    {' '}(첫마디: {result.customer.first_words_condition})
                  </td>
                </tr>
                <tr>
                  <th>정답 셰이드</th>
                  <td>
                    {round?.shelf.filter((c) => result.correct_shade_ids.includes(c.shade_id))
                      .map((c) => `${c.brand} ${c.shade_name}`).join(', ')}
                    {' '}(진열대에서 초록 테두리, 내가 고른 오답은 빨간 테두리)
                  </td>
                </tr>
              </tbody>
            </table>
          </section>
          <section>
            <h2>코치 메모: 이번 판({result.coach_memo.round}판)을 이렇게 정한 이유</h2>
            <SettingsLine memo={result.coach_memo} />
            <button type="button" onClick={startNext} disabled={busy}>다음 판</button>
          </section>
        </>
      )}

      <section>
        <h2>지난 판 기록 (이 브라우저에 저장)</h2>
        {records.length === 0 && <p className="muted">아직 끝난 판이 없습니다.</p>}
        {records.length > 0 && (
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
                  <td>{yesNo(h.settings.hint)}</td>
                  <td>{h.score.total} ({h.score.recommendation}+{h.score.questions})</td>
                  <td>{h.is_correct ? 'O' : 'X'}</td>
                  <td>{h.violated_conditions.join(', ') || '없음'}</td>
                  <td>{DECIDER_NAMES[h.decision.decider] ?? h.decision.decider}</td>
                  <td>{h.decision.reason}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </main>
  )
}
