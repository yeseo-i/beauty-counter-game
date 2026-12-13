"""AI coach (SPEC 11.5). Decides only inside the SPEC 11.1 options.

What the AI sees is built from coach_view(records) and nothing else (coach.py):
no player id, run id, method, virtual user, actual weakness or scenario name.

One decision = one call to an OpenAI-compatible chat completions API, or two when
the AI asks for its one tool (the detail of one past round). The answer is a JSON
object; it is returned as is and checked by the existing checker
(coach.validate_decision). Anything that fails there, or a call that fails,
falls back to the rule coach in the caller (experiments/runner.py, backend/app.py).

Settings, from environment variables or the project's .env file (environment wins):
    LLM_BASE_URL   e.g. the provider's ".../v1" base; /chat/completions is appended
    LLM_MODEL      model name as the provider spells it
    LLM_API_KEY    secret; never printed, logged or written anywhere
    LLM_TIMEOUT    optional, seconds per HTTP request (default 30)
    LLM_JSON_MODE  optional, "0" to stop sending response_format (default on)
"""
import json
import logging
import os
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from .coach import (
    CUSTOMER_TYPE_OPTIONS,
    DIFFICULTY_OPTIONS,
    MAX_REASON_LENGTH,
    PRACTICE_TYPE,
    WEAKNESS_OF_CONDITION,
    WEAKNESSES,
)
from .grading import mistake_conditions
from .inventory import ROOT

log = logging.getLogger(__name__)

ENV_FILE = ROOT / ".env"
ENV_NAMES = ("LLM_BASE_URL", "LLM_MODEL", "LLM_API_KEY", "LLM_TIMEOUT", "LLM_JSON_MODE")
REQUIRED = ("LLM_BASE_URL", "LLM_MODEL", "LLM_API_KEY")

# Decided here (not in SPEC): numbers of the connection.
DEFAULT_TIMEOUT = 30.0     # seconds per HTTP request
RATE_LIMIT_RETRIES = 2     # 429 -> retry at most twice
RETRY_WAITS = (1.0, 2.0)   # seconds before retry 1 and 2 (a Retry-After header wins, up to the cap)
MAX_RETRY_WAIT = 5.0
MAX_CALLS = 2              # per decision: 1, or 2 when the tool is used
TEMPERATURE = 0

# Decided here (not in SPEC): what the summary covers.
RECENT = 5                 # "최근 5판" (same window as the rule coach, SPEC 12.1)
TABLE_ROUNDS = 20          # at most this many rounds are listed one by one
WEAKNESS_ORDER = ("budget", "brightness", "mood", "tone")
TOOL_NAME = "get_round_detail"


# --- settings -------------------------------------------------------------------

def read_env_file(path):
    """KEY=VALUE lines of a .env file, only for ENV_NAMES. Missing file -> {}."""
    out = {}
    try:
        text = Path(path).read_text(encoding="utf-8")
    except FileNotFoundError:
        return out
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        name = name.strip()
        if name.startswith("export "):
            name = name[len("export "):].strip()
        if name in ENV_NAMES:
            out[name] = value.strip().strip('"').strip("'")
    return out


@dataclass(frozen=True)
class LLMConfig:
    base_url: str
    model: str
    api_key: str = field(repr=False)   # never in repr, logs or records
    timeout: float = DEFAULT_TIMEOUT
    json_mode: bool = True

    @property
    def missing(self):
        """Names of required settings that are empty (names only, never values)."""
        return [n for n, v in (("LLM_BASE_URL", self.base_url), ("LLM_MODEL", self.model),
                               ("LLM_API_KEY", self.api_key)) if not v]

    @property
    def ready(self):
        return not self.missing

    @classmethod
    def load(cls, env=None, env_file="default"):
        """From `env` (default os.environ), then the .env file for names env lacks.

        env_file: path, None for no file, default the project's .env (ENV_FILE).
        """
        env = os.environ if env is None else env
        if env_file == "default":
            env_file = ENV_FILE
        values = read_env_file(env_file) if env_file else {}
        for name in ENV_NAMES:
            if env.get(name):
                values[name] = env[name]
        try:
            timeout = float(values.get("LLM_TIMEOUT") or DEFAULT_TIMEOUT)
        except ValueError:
            timeout = DEFAULT_TIMEOUT
        return cls(base_url=(values.get("LLM_BASE_URL") or "").rstrip("/"),
                   model=values.get("LLM_MODEL") or "",
                   api_key=values.get("LLM_API_KEY") or "",
                   timeout=timeout,
                   json_mode=values.get("LLM_JSON_MODE", "1").strip() not in ("0", "false", "no"))


def redact(text, secret):
    """Remove the key from any text before it is logged or written."""
    if text is None:
        return None
    text = str(text)
    if secret:
        text = text.replace(secret, "[REDACTED]")
    return text


# --- summary of the records (computed in code, SPEC 11.5) ------------------------

def round_mistakes(r):
    """SPEC 9.2 mistakes of one coach-view round, as weakness names in WEAKNESS_ORDER."""
    conds = mistake_conditions(r["first_words_condition"], r["asked_conditions"],
                               r["violated_conditions"])
    names = {WEAKNESS_OF_CONDITION[c] for c in conds}
    return [w for w in WEAKNESS_ORDER if w in names]


def _count(rounds):
    counts = {w: 0 for w in WEAKNESS_ORDER}
    for r in rounds:
        for w in round_mistakes(r):
            counts[w] += 1
    return counts


def _trend(before, before_rounds, now, now_rounds):
    """Compare mistakes per round, so windows of different sizes compare fairly."""
    if before == 0 and now == 0:
        return "없음"
    if before == 0:
        return "새로 생김"
    if now == 0:
        return "사라짐"
    a, b = before * now_rounds, now * before_rounds   # before/before_rounds vs now/now_rounds
    if b < a:
        return "줄어듦"
    if b > a:
        return "늘어남"
    return "같음"


def summarize_history(history):
    """What the AI reads first. `history` is coach_view(records), oldest first."""
    if not history:
        raise ValueError("the AI coach needs at least one past round (round 1 is the start setting)")
    n = len(history)
    recent = history[-RECENT:]
    before = history[-2 * RECENT:-RECENT] if n > RECENT else []

    total = _count(history)
    recent_counts = _count(recent)
    before_counts = _count(before) if before else None

    if before:
        trend = {w: _trend(before_counts[w], len(before), recent_counts[w], len(recent))
                 for w in WEAKNESS_ORDER}
        fading = [w for w in WEAKNESS_ORDER if trend[w] in ("사라짐", "줄어듦")]
        growing = [w for w in WEAKNESS_ORDER if trend[w] in ("새로 생김", "늘어남")]
        if fading and growing:
            change = f"옮겨 감: {', '.join(fading)} → {', '.join(growing)}"
        elif fading:
            change = f"줄어듦: {', '.join(fading)}"
        elif growing:
            change = f"늘어남: {', '.join(growing)}"
        else:
            change = "변화 없음"
    else:
        trend = None
        change = "비교할 이전 판 없음"

    last_mistake = {}
    for w in WEAKNESS_ORDER:
        rounds = [r["round"] for r in history if w in round_mistakes(r)]
        last_mistake[w] = rounds[-1] if rounds else None

    clean = 0
    for r in reversed(history):
        if round_mistakes(r):
            break
        clean += 1

    types_total = {t: 0 for t in CUSTOMER_TYPE_OPTIONS}
    for r in history:
        types_total[r["settings"]["customer_type"]] += 1

    table = [{
        "round": r["round"],
        "customer_type": r["settings"]["customer_type"],
        "difficulty": r["settings"]["difficulty"],
        "hint": r["settings"]["hint"],
        "level_up": r["settings"]["level_up"],
        "score": r["score"]["total"],
        "correct": r["is_correct"],
        "mistakes": round_mistakes(r),
    } for r in history[-TABLE_ROUNDS:]]

    return {
        "rounds_played": n,
        "rounds": table,
        "rounds_listed": f"{table[0]['round']}~{table[-1]['round']}판",
        "mistakes_total": total,
        "recent_rounds": f"{recent[0]['round']}~{recent[-1]['round']}판",
        "mistakes_recent": recent_counts,
        "previous_rounds": f"{before[0]['round']}~{before[-1]['round']}판" if before else None,
        "mistakes_previous": before_counts,
        "trend_previous_to_recent": trend,
        "change": change,
        "last_mistake_round": last_mistake,
        "rounds_without_mistake_in_a_row": clean,
        "customer_types_total": types_total,
        "customer_types_recent": [r["settings"]["customer_type"] for r in recent],
        "last_difficulty": history[-1]["settings"]["difficulty"],
        "last_score": history[-1]["score"]["total"],
    }


def round_detail(history, round_no):
    """The tool: one past round as the coach sees it (coach_view fields only)."""
    for r in history:
        if r["round"] == round_no:
            detail = dict(r)
            detail["mistakes"] = round_mistakes(r)
            return detail
    return {"error": f"{round_no}판 기록은 없습니다. 있는 판: 1~{len(history)}"}


# --- prompt ---------------------------------------------------------------------

def _q(values):
    return " | ".join(json.dumps(v, ensure_ascii=False) for v in values)


PRACTICE_LINES = "\n".join(
    f"  - {w} → {PRACTICE_TYPE[w]}" for w in WEAKNESS_ORDER)

SYSTEM_PROMPT = f"""너는 화장품 매장 손님 응대 연습 게임의 코치다. 플레이어가 끝낸 판의 기록을 보고 다음 판의 설정을 정한다.

[코치의 목표]
1. 기록에서 반복되는 약점(같은 조건의 실수)을 찾아, 그 약점을 연습할 수 있는 손님을 보낸다.
2. 약점이 고쳐졌거나 실수가 다른 조건으로 옮겨 가면 그 변화를 따라간다. 지난 실수만 보고 같은 손님을 계속 보내지 않는다.
3. 실수가 보이지 않으면 난이도를 올려, 정말 약점이 없는지 확인한다.
4. reason에는 플레이어가 읽을 짧은 한국어 이유를 쓴다(한두 문장).

[게임 규칙]
- 손님에게는 조건 4개(예산, 밝기, 분위기, 톤)가 있다. 첫마디에 하나가 드러나고, 플레이어는 최대 3번 질문한 뒤 진열대의 셰이드 9개 중 하나를 추천한다.
- 한 판에서 어떤 조건을 어겼거나, 첫마디에 없던 그 조건을 묻지 않았으면 그 조건의 실수 1번으로 센다.
- 약점 이름(조건): budget(예산), brightness(밝기), mood(분위기), tone(톤). 실수가 없으면 none.
- 약점별 연습 손님:
{PRACTICE_LINES}
- 난이도는 쉬움 < 보통 < 어려움. 난이도가 높을수록 진열대에 헷갈리는 오답이 많다.
- 힌트를 켜면 플레이어에게 손님 유형을 알려 준다.

[정할 것: 아래 보기 밖의 값은 쓸 수 없다]
- customer_type: {_q(CUSTOMER_TYPE_OPTIONS)}
- difficulty: {_q(DIFFICULTY_OPTIONS)}
- hint: true | false
- level_up: difficulty가 직전 판 난이도보다 정확히 한 단계 높을 때만 true, 그 밖에는 false. 어려움에서는 더 올릴 수 없다.
- target_weakness: {_q(WEAKNESSES)}
- reason: {MAX_REASON_LENGTH}자 이하의 한국어 문자열

[도구: 결정 하나에 한 번까지, 필요할 때만]
- 기록 요약만으로 판단이 어려우면 한 판의 상세 기록(첫마디 조건, 질문, 물어본 조건, 추천한 셰이드, 어긴 조건, 점수)을 볼 수 있다.
- 쓰려면 다른 글 없이 다음 JSON만 답한다: {{"tool": "{TOOL_NAME}", "round": 판 번호}}

[답 형식]
- JSON 객체 하나만 답한다. 앞뒤에 다른 글을 쓰지 않는다.
- 키는 정확히 다음 6개다: {{"customer_type": ..., "difficulty": ..., "hint": ..., "level_up": ..., "target_weakness": ..., "reason": ...}}"""


def user_prompt(history, next_round, tool_left):
    summary = summarize_history(history)
    tool_line = ("도구: 아직 쓰지 않음 (한 번 쓸 수 있음)" if tool_left
                 else "도구: 이미 썼으므로 더 쓸 수 없다. 이제 결정 JSON을 답하라.")
    return (f"다음 판: {next_round}판\n"
            f"직전 판({history[-1]['round']}판) 난이도: {history[-1]['settings']['difficulty']}\n"
            f"{tool_line}\n\n"
            "기록 요약 (코드로 계산함, JSON):\n"
            "```json\n"
            f"{json.dumps(summary, ensure_ascii=False, separators=(',', ':'))}\n"
            "```")


def tool_result_message(detail):
    return ("도구 결과 (상세 기록, JSON):\n```json\n"
            f"{json.dumps(detail, ensure_ascii=False, separators=(',', ':'))}\n```\n"
            "도구는 더 쓸 수 없다. 이제 결정 JSON을 답하라.")


# --- reading the answer -----------------------------------------------------------

def extract_json(text):
    """(object, extracted) from an answer: the whole text, else the first JSON object in it.

    extracted is True when text around the object had to be dropped. Raises ValueError.
    """
    if not isinstance(text, str) or not text.strip():
        raise ValueError("빈 응답")
    try:
        return json.loads(text), False
    except json.JSONDecodeError:
        pass
    decoder = json.JSONDecoder()
    i = text.find("{")
    while i != -1:
        try:
            obj, _ = decoder.raw_decode(text, i)
            if isinstance(obj, dict):
                return obj, True
        except json.JSONDecodeError:
            pass
        i = text.find("{", i + 1)
    raise ValueError("응답에서 JSON 객체를 찾지 못함")


def is_tool_request(obj):
    return isinstance(obj, dict) and "tool" in obj


# --- the coach --------------------------------------------------------------------

class CallFailed(Exception):
    """An HTTP call that did not give an answer. The message never holds the key."""


@dataclass
class AIAnswer:
    """What the AI coach returns: the decision as the AI gave it (None when the call
    failed or gave no decision) and the trace to record (SPEC 11.5)."""
    decision: object
    trace: dict


def new_trace():
    return {"ai_calls": 0, "http_requests": 0, "tool_used": False, "tool_round": None,
            "elapsed_ms": 0, "json_extracted": False, "prompt_chars": 0,
            "error": None, "raw_response": None, "fallback_reason": None,
            "transcript_id": None}


def finish_trace(trace, valid, invalid_reasons):
    """After the checker ran: keep the raw answer only when invalid, and say why it fell back."""
    trace = dict(trace)
    if valid:
        trace["raw_response"] = None
        trace["fallback_reason"] = None
    else:
        trace["fallback_reason"] = trace["error"] or "보기 밖의 답: " + "; ".join(invalid_reasons)
    return trace


class AICoach:
    def __init__(self, config, transport=None, sleep=time.sleep, clock=time.monotonic):
        self.config = config
        self._client = httpx.Client(transport=transport, timeout=config.timeout)
        self._sleep = sleep
        self._clock = clock
        self._lock = threading.Lock()
        self._transcript = None
        self._decision_no = 0

    @classmethod
    def from_env(cls, env=None, env_file="default", **kw):
        return cls(LLMConfig.load(env, env_file), **kw)

    @property
    def ready(self):
        return self.config.ready

    def status(self):
        """For /api/config: never the key, only whether settings are present."""
        if self.ready:
            return {"ready": True, "note": "AI 코치가 정합니다 (보기 밖의 답이면 단순 코치가 대신 정함)"}
        return {"ready": False,
                "note": f"{', '.join(self.config.missing)} 설정이 없어 단순 코치가 대신 정합니다"}

    def set_transcript(self, path):
        """Experiments: write every AI request and response to this JSONL file (no key)."""
        self._transcript = Path(path) if path else None
        if self._transcript:
            self._transcript.parent.mkdir(parents=True, exist_ok=True)
            self._transcript.write_text("", encoding="utf-8")

    def _secret(self, text):
        return redact(text, self.config.api_key)

    def _write_transcript(self, entry):
        if self._transcript is None:
            return
        line = self._secret(json.dumps(entry, ensure_ascii=False))
        with self._lock, open(self._transcript, "a", encoding="utf-8") as f:
            f.write(line + "\n")

    def _post(self, messages, trace, transcript_id, call_no):
        """One AI call (with up to two retries on 429). Returns the answer text."""
        body = {"model": self.config.model, "messages": messages, "temperature": TEMPERATURE}
        if self.config.json_mode:
            body["response_format"] = {"type": "json_object"}
        headers = {"Authorization": f"Bearer {self.config.api_key}"}
        url = f"{self.config.base_url}/chat/completions"
        trace["ai_calls"] += 1
        for attempt in range(RATE_LIMIT_RETRIES + 1):
            trace["http_requests"] += 1
            entry = {"transcript_id": transcript_id, "call": call_no, "attempt": attempt + 1,
                     "request": body}
            started = self._clock()
            try:
                resp = self._client.post(url, json=body, headers=headers)
            except httpx.TimeoutException:
                entry.update(error="시간 초과", elapsed_ms=self._ms(started))
                self._write_transcript(entry)
                raise CallFailed(f"AI 응답 없음: {self.config.timeout:g}초 시간 초과")
            except httpx.HTTPError as exc:
                entry.update(error=type(exc).__name__, elapsed_ms=self._ms(started))
                self._write_transcript(entry)
                raise CallFailed(f"AI 연결 실패: {type(exc).__name__}")
            entry.update(status=resp.status_code, response=resp.text, elapsed_ms=self._ms(started))
            self._write_transcript(entry)
            if resp.status_code == 429:
                if attempt < RATE_LIMIT_RETRIES:
                    self._sleep(self._retry_wait(resp, attempt))
                    continue
                raise CallFailed(f"AI 한도 초과(429)가 {RATE_LIMIT_RETRIES + 1}번 이어짐")
            if resp.status_code != 200:
                trace["raw_response"] = self._secret(resp.text[:2000])
                raise CallFailed(f"AI 오류 응답: HTTP {resp.status_code}")
            try:
                return resp.json()["choices"][0]["message"]["content"]
            except (ValueError, KeyError, IndexError, TypeError):
                trace["raw_response"] = self._secret(resp.text[:2000])
                raise CallFailed("AI 응답 형식이 chat completions가 아님")
        raise AssertionError("unreachable")

    def _retry_wait(self, resp, attempt):
        try:
            wait = float(resp.headers.get("retry-after", ""))
        except ValueError:
            wait = RETRY_WAITS[attempt]
        return max(0.0, min(wait, MAX_RETRY_WAIT))

    def _ms(self, started):
        return int(round((self._clock() - started) * 1000))

    def decide(self, history, seed, next_round):
        """decide(history, seed, next_round) like the other coaches; returns AIAnswer.

        `seed` is not used: the AI's decision does not depend on it. It is accepted so
        the coach has the same signature as the rule coach and the random method.
        """
        trace = new_trace()
        with self._lock:
            self._decision_no += 1
            trace["transcript_id"] = self._decision_no
        started = self._clock()
        try:
            decision = self._decide(history, next_round, trace)
        except CallFailed as exc:
            decision = None
            trace["error"] = self._secret(str(exc))
        except Exception as exc:  # never let the AI path break a round
            decision = None
            trace["error"] = self._secret(f"AI 코치 내부 오류: {type(exc).__name__}")
        trace["elapsed_ms"] = self._ms(started)
        if trace["error"]:
            log.warning("AI coach fell back for round %s: %s", next_round, trace["error"])
        return AIAnswer(decision, trace)

    def _decide(self, history, next_round, trace):
        if not self.ready:
            raise CallFailed(f"{', '.join(self.config.missing)} 설정이 없어 AI를 부르지 않음")
        messages = [{"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt(history, next_round, tool_left=True)}]
        for call_no in range(1, MAX_CALLS + 1):
            trace["prompt_chars"] += sum(len(m["content"]) for m in messages)
            text = self._post(messages, trace, trace["transcript_id"], call_no)
            trace["raw_response"] = self._secret(text)
            try:
                obj, extracted = extract_json(text)
            except ValueError as exc:
                raise CallFailed(f"AI 답을 JSON으로 읽지 못함: {exc}")
            trace["json_extracted"] = trace["json_extracted"] or extracted
            if not is_tool_request(obj):
                return obj
            if trace["tool_used"]:
                raise CallFailed("AI가 도구를 두 번 쓰려 함 (결정당 한 번까지)")
            trace["tool_used"] = True
            asked = obj.get("round")
            trace["tool_round"] = asked if isinstance(asked, int) and not isinstance(asked, bool) else None
            if obj.get("tool") != TOOL_NAME:
                detail = {"error": f"없는 도구입니다. 쓸 수 있는 도구: {TOOL_NAME}"}
            elif trace["tool_round"] is None:
                detail = {"error": "round는 판 번호(정수)여야 합니다"}
            else:
                detail = round_detail(history, trace["tool_round"])
            messages = messages + [
                {"role": "assistant", "content": text},
                {"role": "user", "content": tool_result_message(detail)},
            ]
        raise CallFailed("AI가 도구를 두 번 쓰려 함 (결정당 한 번까지)")
