"""The manager's end-of-day journal (SPEC 18.11). Presentation only.

Separate from the coach that picks customers: its own facts, its own prompt, its own
answer check. It never changes a coach decision, a score or a record, and the AI coach
(coach_ai.py: SYSTEM_PROMPT, summary, decide) is not changed by it.

What the AI gets is only facts computed here from one closed day's finished rounds:
per customer the customer type, score, correct or not, first-words condition, asked
conditions and violated conditions; mistake counts per condition (SPEC 9.2); the
average score of customers 1-5 and 6-10; runs of satisfied customers in a row.
No player id, seed, shade id, hidden condition value or coach decision.

One AI call per journal. Without an AI (COACH_METHOD=rule, settings missing) or when
the call fails or the answer breaks a rule below, a short code-made memo is used
instead and signed "점장 메모(자동)".
"""
import json
import re
from collections import Counter

from . import coach_ai
from .grading import mistake_conditions
from .inventory import CONDITIONS
from .presentation import CUSTOMERS_PER_DAY, day_of

SIGN_AI = "AI 점장"
SIGN_AUTO = "점장 메모(자동)"
BY_AI, BY_AUTO = "ai", "auto"

# Decided here (written in SPEC 18.11): limits of the AI's journal.
MIN_SENTENCES = 3
MAX_SENTENCES = 5
MAX_CHARS = 600
HALF = CUSTOMERS_PER_DAY // 2        # "앞 5판 / 뒤 5판"
MIN_RUN = 2                          # a run of satisfied customers is listed from 2 in a row


class DayNotClosed(ValueError):
    """The day does not have all its customers yet."""


# --- facts (code only) ------------------------------------------------------------

def day_facts(records, day):
    """Facts of one closed day, from finished-round records (SPEC 14.1 fields).

    Satisfied = correct (stars 2 or 3, SPEC 18.3: the customer buys).
    """
    rows = []
    for r in sorted(records, key=lambda r: r["round"]):
        d, no = day_of(r["round"])
        if d != day:
            continue
        first = r["customer"]["first_words_condition"]
        rows.append({
            "customer_no": no,
            "customer_type": r["settings"]["customer_type"],
            "score": r["score"]["total"],
            "is_correct": bool(r["is_correct"]),
            "first_words_condition": first,
            "asked_conditions": list(r["asked_conditions"]),
            "violated_conditions": list(r["violated_conditions"]),
            "mistakes": mistake_conditions(first, r["asked_conditions"], r["violated_conditions"]),
        })
    if len(rows) != CUSTOMERS_PER_DAY:
        raise DayNotClosed(f"day {day} has {len(rows)} of {CUSTOMERS_PER_DAY} customers")

    counts = Counter(c for row in rows for c in row["mistakes"])
    runs, start = [], None
    for row in rows + [None]:
        if row is not None and row["is_correct"]:
            start = row["customer_no"] if start is None else start
            continue
        if start is not None:
            end = (row["customer_no"] - 1) if row is not None else rows[-1]["customer_no"]
            if end - start + 1 >= MIN_RUN:
                runs.append({"from": start, "to": end, "length": end - start + 1})
            start = None
    avg = lambda xs: round(sum(xs) / len(xs), 1)
    return {
        "day": day,
        "customers": len(rows),
        "rounds": rows,
        "correct_count": sum(row["is_correct"] for row in rows),
        "mistake_counts": {c: counts[c] for c in CONDITIONS},
        "score_first_half": avg([row["score"] for row in rows[:HALF]]),
        "score_second_half": avg([row["score"] for row in rows[HALF:]]),
        "satisfied_runs": runs,
    }


# --- prompt -------------------------------------------------------------------------

JOURNAL_SYSTEM_PROMPT = """너는 화장품 매장의 점장이다. 오늘 하루(손님 10명) 영업을 마친 직원(플레이어)에게 마감 일지를 써 준다.

[쓰는 법]
- 3~5문장의 한국어. 점장이 직원에게 직접 말하는 말투로 쓴다(예: "~했어요", "~해 봐요").
- 꼭 담을 것: 잘한 점 하나, 아쉬운 점 하나, 내일 연습할 것 하나.
- 아래 [오늘 기록]에 있는 사실만 쓴다. 손님의 말을 인용하지 않는다. 기록에 없는 숫자, 손님, 제품, 사건을 지어내지 않는다. 숫자는 기록에 있는 숫자 그대로 쓴다.
- 인사말과 서명은 쓰지 않는다(서명은 화면이 붙인다).

[기록의 낱말]
- 정답: 손님 조건에 모두 맞는 립스틱을 추천함(손님이 만족해 삼).
- 첫마디: 손님이 처음에 스스로 말한 조건.
- 물어봄: 직원이 질문으로 확인한 조건.
- 어김: 추천한 립스틱이 맞지 않은 조건.
- 실수: 어긴 조건, 또는 첫마디에 없고 묻지도 않은 조건.
- 조건은 톤, 밝기, 분위기, 예산 4가지다.

[답 형식] JSON 객체 하나만, 앞뒤에 다른 글 없이: {"journal": "일지 글"}"""


def _join(conds):
    return "+".join(conds) if conds else "없음"


def render_facts(f):
    lines = [f"[오늘 기록] {f['day']}일차, 손님 {f['customers']}명",
             "손님별 (번호, 손님 유형, 점수, 결과, 첫마디, 물어봄, 어김, 실수):"]
    for r in f["rounds"]:
        lines.append(f"{r['customer_no']}, {r['customer_type']}, {r['score']}점, "
                     f"{'정답' if r['is_correct'] else '오답'}, 첫마디 {r['first_words_condition']}, "
                     f"물어봄 {_join(r['asked_conditions'])}, 어김 {_join(r['violated_conditions'])}, "
                     f"실수 {_join(r['mistakes'])}")
    lines.append(f"맞힌 손님: {f['correct_count']}명")
    lines.append("조건별 실수 수: " + ", ".join(f"{c} {n}" for c, n in f["mistake_counts"].items()))
    lines.append(f"점수 흐름: 앞 {HALF}명(1~{HALF}번) 평균 {f['score_first_half']}점, "
                 f"뒤 {HALF}명({HALF + 1}~{CUSTOMERS_PER_DAY}번) 평균 {f['score_second_half']}점")
    runs = f["satisfied_runs"]
    lines.append("연속 만족(정답) 구간: " + (", ".join(
        f"{r['from']}~{r['to']}번({r['length']}명)" for r in runs) if runs else "없음"))
    return "\n".join(lines)


def journal_messages(facts):
    return [{"role": "system", "content": JOURNAL_SYSTEM_PROMPT},
            {"role": "user", "content": render_facts(facts)}]


# --- checking the AI's journal ------------------------------------------------------

NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")
SENTENCE_END_RE = re.compile(r"(?<=[.!?。])\s+")


def _numbers(text):
    return {float(x) for x in NUMBER_RE.findall(text)}


def sentences(text):
    return [s for s in SENTENCE_END_RE.split(text.strip()) if s.strip()]


def check_journal(obj, facts_text):
    """The journal text, or raise ValueError with why it cannot be used."""
    if not isinstance(obj, dict) or not isinstance(obj.get("journal"), str):
        raise ValueError('"journal" 글이 없음')
    text = " ".join(obj["journal"].split())
    if not text:
        raise ValueError("빈 일지")
    if len(text) > MAX_CHARS:
        raise ValueError(f"{MAX_CHARS}자를 넘음 ({len(text)}자)")
    n = len(sentences(text))
    if not MIN_SENTENCES <= n <= MAX_SENTENCES:
        raise ValueError(f"{MIN_SENTENCES}~{MAX_SENTENCES}문장이 아님 ({n}문장)")
    extra = sorted(_numbers(text) - _numbers(facts_text))
    if extra:
        raise ValueError("기록에 없는 숫자: " + ", ".join(f"{x:g}" for x in extra))
    return text


# --- the code-made memo -------------------------------------------------------------

def auto_journal(f):
    """Short sentences from the facts only (3-5 sentences, numbers from the facts)."""
    out = []
    c = f["correct_count"]
    if c:
        out.append(f"오늘 손님 {f['customers']}명 중 {c}명에게 조건에 맞는 립스틱을 추천했어요.")
    else:
        out.append(f"오늘 손님 {f['customers']}명을 끝까지 응대했어요.")
    if f["satisfied_runs"]:
        best = max(f["satisfied_runs"], key=lambda r: (r["length"], -r["from"]))
        out.append(f"{best['from']}~{best['to']}번 손님은 {best['length']}명 연속으로 만족했어요.")
    counts = f["mistake_counts"]
    worst = max(CONDITIONS, key=lambda c: (counts[c], -CONDITIONS.index(c)))
    if counts[worst]:
        out.append(f"가장 많이 놓친 조건은 {worst}({counts[worst]}번)이에요.")
    else:
        out.append("오늘은 놓친 조건이 없었어요.")
    out.append(f"점수는 앞 {HALF}명 평균 {f['score_first_half']}점, "
               f"뒤 {HALF}명 평균 {f['score_second_half']}점이었어요.")
    if counts[worst]:
        out.append(f"내일은 {worst} 조건을 꼭 확인하고 추천해 봐요.")
    else:
        out.append("내일도 네 가지 조건을 모두 확인하는 습관을 이어 가 봐요.")
    return " ".join(out)


def result(day, text, by, fallback_reason=None):
    return {"day": day, "text": text, "by": by,
            "signature": SIGN_AI if by == BY_AI else SIGN_AUTO,
            "fallback_reason": fallback_reason}


def write_journal(facts, ai=None):
    """One journal for one closed day: at most one AI call.

    ai: a coach_ai.AICoach (its connection is reused: same settings, retries, key
    redaction; its decide() and prompt are not used), or None for the code-made memo.
    """
    if ai is None:
        return result(facts["day"], auto_journal(facts), BY_AUTO, "AI를 쓰지 않는 설정")
    if not ai.ready:
        return result(facts["day"], auto_journal(facts), BY_AUTO,
                      f"{', '.join(ai.config.missing)} 설정이 없어 AI를 부르지 않음")
    messages = journal_messages(facts)
    trace = coach_ai.new_trace()
    try:
        text = ai._post(messages, trace, None, 1)   # one HTTP call (+ the 429 retries)
        obj, _ = coach_ai.extract_json(text)
        journal = check_journal(obj, messages[1]["content"])
    except coach_ai.CallFailed as exc:
        return result(facts["day"], auto_journal(facts), BY_AUTO, ai._secret(str(exc)))
    except ValueError as exc:
        return result(facts["day"], auto_journal(facts), BY_AUTO,
                      ai._secret(f"일지 규칙에 맞지 않음: {exc}"))
    except Exception as exc:  # never let the journal break the day close
        return result(facts["day"], auto_journal(facts), BY_AUTO,
                      f"일지 내부 오류: {type(exc).__name__}")
    return result(facts["day"], journal, BY_AI)
