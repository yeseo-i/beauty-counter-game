// "게임 방법" (SPEC 18.10), two pages: four picture cards with what makes a pick correct,
// then what the buttons do. Text and pictures only, in the start screen's pixel style. The pictures are small copies of the real screen parts filled with
// fixed examples, never the open round, so nothing hidden (SPEC 14.3) can show here.
import { useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import type { Look } from '../api'
import CounterBackdrop from './CounterBackdrop'
import Customer from './Customer'
import { Lipstick } from './Shelf'
import Stars from './Stars'

const EXAMPLE_LOOK: Look = {
  skin: 'tint2', hair_color: 'brown1', hair_style: 'Woman2', eyes: 'Brown', shirt: 'pine',
}
const EXAMPLE_COLOURS = [
  '#f08a7e', '#d9485f', '#b5495b', '#e26d5a', '#c2185b', '#a1453c', '#eb9aa8', '#8c2f39', '#cf7a6b',
]
const EXAMPLE_PICK = 4

function CustomerPicture() {
  return (
    <div className="how-scene">
      <div className="counter-scene">
        <CounterBackdrop />
        <Customer look={EXAMPLE_LOOK} mood={null} />
        <div className="bubble">가볍고 밝은 색이 좋아요</div>
        <div className="counter-top" />
      </div>
    </div>
  )
}

function QuestionPicture() {
  return (
    <div className="how-ask">
      <div className="ask-left">남은 질문
        <span className="pips"><span className="pip on" /><span className="pip on" /><span className="pip" /></span>
      </div>
      <span className="ask-btn how-asked">생각하신 가격대가 있으세요?</span>
      <span className="ask-btn">생기 있고 또렷한 느낌이 좋으세요, 차분한 느낌이 좋으세요?</span>
    </div>
  )
}

function ShelfPicture() {
  return (
    <div className="how-shelf">
      {[0, 3, 6].map((from) => (
        <div className="how-shelf-row" key={from}>
          {EXAMPLE_COLOURS.slice(from, from + 3).map((hex, i) => (
            <span key={hex} className={from + i === EXAMPLE_PICK ? 'how-pick' : undefined}>
              <Lipstick hex={hex} />
            </span>
          ))}
        </div>
      ))}
    </div>
  )
}

function ReceiptPicture() {
  return (
    <div className="how-result">
      <Stars value={3} max={3} size="lg" />
      <div className="receipt">
        <div className="receipt-head"><div className="receipt-store">PERFECT MATCH</div></div>
        <div className="receipt-rule" />
        <div className="receipt-line strong"><span>판정</span><span className="ok">정답</span></div>
        <div className="receipt-line total"><span>점수</span><span>100점</span></div>
      </div>
    </div>
  )
}

const STEPS: { title: string; lines: string[]; picture: ReactNode }[] = [
  { title: '손님이 와요', lines: ['손님 말에 힌트가 있어요.', '잘 들어 보세요.'], picture: <CustomerPicture /> },
  { title: '궁금한 걸 물어봐요', lines: ['질문 버튼을 눌러요.', '3개까지 물어볼 수 있어요.'], picture: <QuestionPicture /> },
  { title: '립스틱을 골라요', lines: ['9개 중 딱 맞는 1개를 골라요.', '립스틱 아래 이름표를 봐요.'], picture: <ShelfPicture /> },
  { title: '점수를 봐요', lines: ['별 3개가 최고예요.', '점장님이 다음 손님을 보내요.'], picture: <ReceiptPicture /> },
]

// What makes a pick correct (SPEC 8.1): all four conditions match. Same order as the
// price tag's labels, with the label words put plainly.
const MATCHES: { name: string; text: string; dot: string }[] = [
  { name: '색 느낌', text: '웜톤은 노란빛, 쿨톤은 푸른빛', dot: '#e0a03c' },
  { name: '밝기', text: '밝은 편, 중간, 어두운 편', dot: '#f2a48e' },
  { name: '선명 / 차분', text: '선명은 눈에 확 띄는 색, 차분은 튀지 않는 색', dot: '#c2405f' },
  { name: '가격대', text: '저가는 싼 것, 중가는 중간, 고가는 비싼 것', dot: '#8a9a6b' },
]

const BUTTONS: [string, string][] = [
  ['오늘 다시하기', '오늘 만난 손님만 지우고, 오늘 첫 손님부터 다시 해요.'],
  ['처음부터 다시하기', '기록을 모두 지우고 시작 화면으로 가요.'],
  ['시작 화면', '기록은 그대로 두고 시작 화면으로 가요.'],
  ['N일차 시작', '하루에 손님 10명이 와요. 다 만나고 마감 정산에서 누르면 다음 날이 시작돼요.'],
]

function StepsPage() {
  return (
    <>
      <ol className="how-steps">
        {STEPS.map((s, i) => (
          <li key={s.title} className="how-card">
            <div className="how-pic" aria-hidden="true">{s.picture}</div>
            <h3><span className="how-num">{i + 1}</span>{s.title}</h3>
            {s.lines.map((l) => <p key={l}>{l}</p>)}
          </li>
        ))}
      </ol>
      <section className="how-match">
        <h3>이러면 정답! <span>네 가지가 모두 손님 마음과 같아야 해요.</span></h3>
        <ul>
          {MATCHES.map((m) => (
            <li key={m.name}>
              <i style={{ background: m.dot }} aria-hidden="true" /><b>{m.name}</b><span>{m.text}</span>
            </li>
          ))}
        </ul>
      </section>
    </>
  )
}

function ButtonsPage() {
  return (
    <>
      <dl className="how-buttons">
        {BUTTONS.map(([b, d]) => <div key={b}><dt>{b}</dt><dd>{d}</dd></div>)}
      </dl>
      <ul className="how-notes">
        <li>기록은 지금 쓰는 기기의 이 브라우저에만 저장돼요.</li>
        <li>점장님이 다음 손님을 고를 때 몇 초 기다릴 수 있어요.</li>
      </ul>
    </>
  )
}

const PAGES = [
  { title: '이렇게 해요', body: <StepsPage /> },
  { title: '버튼 설명', body: <ButtonsPage /> },
]

export default function HowToPlay({ onClose }: { onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null)
  const title = useRef<HTMLHeadingElement>(null)
  const [page, setPage] = useState(0)
  useEffect(() => {
    const d = ref.current
    if (d && !d.open) d.showModal()
    return () => d?.close()
  }, [])
  // A new page starts at its title, for the eye (scrolled to the top) and for screen readers.
  useEffect(() => {
    ref.current?.scrollTo(0, 0)
    title.current?.focus()
  }, [page])
  const last = page === PAGES.length - 1
  return (
    <dialog ref={ref} className="how" aria-labelledby="how-title"
      onCancel={(e) => { e.preventDefault(); onClose() }}>
      <header className="how-head">
        <h2 id="how-title" ref={title} tabIndex={-1} className="how-ribbon">{PAGES[page].title}</h2>
        <button type="button" className="px-btn how-close" onClick={onClose}>닫기</button>
      </header>
      <div className="how-page">{PAGES[page].body}</div>
      <footer className="how-foot">
        {page > 0
          ? <button type="button" className="px-btn" onClick={() => setPage(page - 1)}>◀ 이전</button>
          : <span />}
        <span className="how-count">{page + 1} / {PAGES.length}</span>
        {last
          ? <button type="button" className="px-btn px-btn-main" onClick={onClose}>알겠어요!</button>
          : <button type="button" className="px-btn px-btn-main" onClick={() => setPage(page + 1)}>다음 ▶</button>}
      </footer>
    </dialog>
  )
}
