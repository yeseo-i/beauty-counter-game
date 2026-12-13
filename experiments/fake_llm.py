"""A fake OpenAI-compatible chat completions server, for tests and dry runs.

No network and no real model: an httpx.MockTransport answers every request.
Use it to check the AI coach's plumbing (fallback, retries, records, transcript)
and to count how many AI calls an experiment makes. Its decisions say nothing
about how a real model would decide.

    FakeLLM(script=[...])   answers from a list, one item per HTTP request:
        a str (the message content), an int (an HTTP status with an empty body),
        an Exception (raised, e.g. httpx.ReadTimeout), or a callable(request_body)
        returning one of these.
    FakeLLM()               answers with simple_policy (below) for every request.
"""
import json
import re

import httpx

from backend.game.coach import PRACTICE_TYPE, level_up_for, step_difficulty
from backend.game.coach_ai import TOOL_NAME, WEAKNESS_ORDER

COUNTS_RE = re.compile(r"^최근 \d+~\d+판: (.*)$", re.M)
CLEAN_RE = re.compile(r"^연속 무실수: (\d+)판$", re.M)
TYPES_RE = re.compile(r"^보낸 손님: (.*)$", re.M)
ROW_RE = re.compile(r"^(\d+),([^,]+),([^,]+),([OX]),([OX]),(\d+),(\S+)$", re.M)


def summary_of(body):
    """The few facts simple_policy needs, read off the first user message (SPEC 11.5 text)."""
    text = next(m for m in body["messages"] if m["role"] == "user")["content"]
    pairs = lambda line: {k: int(v) for k, v in (x.rsplit(" ", 1) for x in line.split(", "))}
    rows = ROW_RE.findall(text)
    last = rows[-1]
    return {"mistakes_recent": pairs(COUNTS_RE.search(text).group(1)),
            "clean_streak": int(CLEAN_RE.search(text).group(1)),
            "customer_types_total": pairs(TYPES_RE.search(text).group(1)),
            "last_round": int(last[0]), "last_difficulty": last[2], "last_score": int(last[5])}


def tool_already_used(body):
    return any(m["role"] == "assistant" for m in body["messages"])


def simple_policy(body):
    """A fixed, rule-like answer read off the summary. Asks for the tool once when the
    last round scored under 60 (a wrong recommendation), so dry runs exercise both
    one-call and two-call decisions."""
    s = summary_of(body)
    if not tool_already_used(body) and s["last_score"] < 60:
        return json.dumps({"tool": TOOL_NAME, "round": s["last_round"]})
    recent = s["mistakes_recent"]
    best = max(recent[w] for w in WEAKNESS_ORDER)
    target = "none" if best == 0 else next(w for w in WEAKNESS_ORDER if recent[w] == best)
    if target == "none":
        types = s["customer_types_total"]
        customer_type = min(types, key=lambda t: types[t])
    else:
        customer_type = PRACTICE_TYPE[target]
    previous = s["last_difficulty"]
    step = 1 if s["clean_streak"] >= 2 else -1 if s["last_score"] < 50 else 0
    difficulty = step_difficulty(previous, step)
    return json.dumps({
        "customer_type": customer_type, "difficulty": difficulty,
        "hint": s["last_score"] < 50, "level_up": level_up_for(difficulty, previous),
        "target_weakness": target,
        "reason": f"최근 실수가 가장 많은 쪽({target})을 연습합니다.",
    }, ensure_ascii=False)


def completion(content):
    return {"id": "fake", "object": "chat.completion", "model": "fake",
            "choices": [{"index": 0, "message": {"role": "assistant", "content": content},
                         "finish_reason": "stop"}]}


class FakeLLM:
    def __init__(self, script=None, policy=simple_policy, expect_key=None):
        self.script = list(script) if script is not None else None
        self.policy = policy
        self.expect_key = expect_key
        self.requests = []    # request bodies, in order
        self.headers = []     # request headers, in order (tests check the key is sent)

    def handler(self, request):
        body = json.loads(request.content)
        self.requests.append(body)
        self.headers.append(dict(request.headers))
        if self.expect_key is not None and request.headers.get("authorization") != f"Bearer {self.expect_key}":
            return httpx.Response(401, json={"error": "bad key"})
        if self.script is None:
            item = self.policy(body)
        else:
            if not self.script:
                raise AssertionError("fake LLM got more requests than scripted")
            item = self.script.pop(0)
            if callable(item):
                item = item(body)
        if isinstance(item, Exception):
            raise item
        if isinstance(item, int):
            return httpx.Response(item, text="")
        if isinstance(item, httpx.Response):
            return item
        return httpx.Response(200, json=completion(item))

    @property
    def transport(self):
        return httpx.MockTransport(self.handler)
