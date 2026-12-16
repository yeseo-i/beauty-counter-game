"""The manager's end-of-day journal (SPEC 18.11), with a fake AI only.

Covers: a normal AI journal, the code-made memo when the AI fails or breaks a rule,
one AI call per day (also for a second request, as after a reload, and for two at
once), what the AI is given (facts only: no player id, seed, shade, hidden condition
value or coach decision), COACH_METHOD=rule never calls the AI, and the AI coach that
picks customers is not touched by the journal.

No test reads the real .env, calls a real AI, touches records/ or a running server.
"""
import json
import threading

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.game import coach_ai, day_journal
from backend.game.coach_ai import SYSTEM_PROMPT, AICoach, LLMConfig
from backend.game.day_journal import (
    JOURNAL_SYSTEM_PROMPT,
    SIGN_AI,
    SIGN_AUTO,
    auto_journal,
    check_journal,
    day_facts,
    render_facts,
)
from backend.game.inventory import CONDITIONS
from experiments.fake_llm import FakeLLM, simple_policy
from tests.test_api import Player, seeds

FAKE_KEY = "sk-FAKE-journal-key-0a1b2c3d"
CONFIG = LLMConfig("http://fake-llm.invalid/v1", "fake-model", FAKE_KEY)
GOOD_JOURNAL = ("오늘 손님 10명을 끝까지 응대했어요. 질문으로 조건을 확인하려는 모습이 좋았어요. "
                "놓친 조건이 있던 손님은 아쉬웠어요. 내일은 첫마디에 없던 조건을 꼭 물어봐요.")


@pytest.fixture(autouse=True)
def no_llm_env(monkeypatch):
    for name in coach_ai.ENV_NAMES + ("COACH_METHOD", "RECORDS_DIR"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(coach_ai, "ENV_FILE", None)   # never read the real .env


def is_journal(body):
    return body["messages"][0]["content"] == JOURNAL_SYSTEM_PROMPT


class Fake(FakeLLM):
    """Coach decisions by simple_policy; journal requests by `journal` (str, int status,
    Exception or callable(body)). Counts journal requests separately."""

    def __init__(self, journal=json.dumps({"journal": GOOD_JOURNAL}, ensure_ascii=False)):
        self.journal = journal
        self.journal_bodies = []
        super().__init__(policy=self.answer, expect_key=FAKE_KEY)

    def answer(self, body):
        if not is_journal(body):
            return simple_policy(body)
        self.journal_bodies.append(body)
        item = self.journal
        return item(body) if callable(item) else item


def ai_client(tmp_path, fake):
    coach = AICoach(CONFIG, transport=fake.transport, sleep=lambda s: None)
    app = create_app(coach_method="ai", ai_coach=coach, new_seed=seeds(),
                     records_dir=tmp_path / "records", static_dir=tmp_path / "no_dist")
    return TestClient(app)


def play_day(client, player_id="p1", picks=None):
    """Ten finished rounds (one day). picks: per round "correct" / "wrong" (default mixed)."""
    p = Player(client, player_id)
    picks = picks or ["correct", "wrong", "correct", "correct", "wrong",
                      "correct", "correct", "correct", "wrong", "correct"]
    for pick in picks:
        p.play(pick=pick)
    return p


def journal(client, history, day=1):
    return client.post("/api/day/journal", json={"history": history, "day": day})


# --- facts ------------------------------------------------------------------------

def test_facts_are_computed_from_the_day():
    c = TestClient(create_app(coach_method="rule", new_seed=seeds()))
    p = play_day(c)
    f = day_facts(p.history, 1)
    assert f["customers"] == 10 and [r["customer_no"] for r in f["rounds"]] == list(range(1, 11))
    for r, rec in zip(f["rounds"], p.history):
        assert r["customer_type"] == rec["settings"]["customer_type"]
        assert r["score"] == rec["score"]["total"]
        assert r["is_correct"] == rec["is_correct"]
        assert r["violated_conditions"] == rec["violated_conditions"]
        assert r["asked_conditions"] == rec["asked_conditions"]
        assert r["first_words_condition"] == rec["customer"]["first_words_condition"]
    assert f["correct_count"] == 7
    scores = [rec["score"]["total"] for rec in p.history]
    assert f["score_first_half"] == round(sum(scores[:5]) / 5, 1)
    assert f["score_second_half"] == round(sum(scores[5:]) / 5, 1)
    # correct at 1, 3-4, 6-8, 10 -> runs of 2 or more: 3~4, 6~8
    assert f["satisfied_runs"] == [{"from": 3, "to": 4, "length": 2},
                                   {"from": 6, "to": 8, "length": 3}]
    assert set(f["mistake_counts"]) == set(CONDITIONS)
    assert sum(f["mistake_counts"].values()) == sum(len(r["mistakes"]) for r in f["rounds"])


def test_facts_need_a_closed_day():
    c = TestClient(create_app(coach_method="rule", new_seed=seeds()))
    p = Player(c)
    for _ in range(9):
        p.play()
    with pytest.raises(day_journal.DayNotClosed):
        day_facts(p.history, 1)
    assert journal(c, p.history).status_code == 422
    p.play()
    assert journal(c, p.history).status_code == 200
    assert journal(c, p.history, day=2).status_code == 422


def test_auto_journal_is_3_to_5_sentences_with_numbers_from_the_facts():
    c = TestClient(create_app(coach_method="rule", new_seed=seeds()))
    for picks in (None, ["correct"] * 10, ["wrong"] * 10):
        p = play_day(c, player_id=f"p{len(picks or [])}{(picks or ['x'])[0]}", picks=picks)
        f = day_facts(p.history, 1)
        text = auto_journal(f)
        assert check_journal({"journal": text}, render_facts(f)) == text


# --- the AI journal ------------------------------------------------------------------

def test_normal_ai_journal(tmp_path):
    fake = Fake()
    c = ai_client(tmp_path, fake)
    p = play_day(c)
    r = journal(c, p.history)
    assert r.status_code == 200, r.text
    assert r.json() == {"day": 1, "text": GOOD_JOURNAL, "by": "ai", "signature": SIGN_AI,
                        "fallback_reason": None}
    assert len(fake.journal_bodies) == 1
    body = fake.journal_bodies[0]
    assert body["messages"][1]["content"] == render_facts(day_facts(p.history, 1))
    assert body["temperature"] == 0


@pytest.mark.parametrize("answer, words", [
    (500, "HTTP 500"),
    (httpx.ConnectError("down"), "연결 실패"),
    ("일지입니다", "JSON"),
    (json.dumps({"text": GOOD_JOURNAL}), '"journal"'),
    (json.dumps({"journal": "좋았어요. 내일 봐요."}, ensure_ascii=False), "3~5문장"),
    (json.dumps({"journal": "오늘 손님 12명 중 11명이 만족했어요. 잘했어요. 내일도 해 봐요."},
                ensure_ascii=False), "기록에 없는 숫자"),
    (json.dumps({"journal": "좋아요. " * 6}, ensure_ascii=False), "3~5문장"),
])
def test_failure_gives_the_code_made_memo(tmp_path, answer, words):
    fake = Fake(journal=answer)
    c = ai_client(tmp_path, fake)
    p = play_day(c)
    r = journal(c, p.history).json()
    assert r["by"] == "auto" and r["signature"] == SIGN_AUTO
    assert r["text"] == auto_journal(day_facts(p.history, 1))
    assert words in r["fallback_reason"], r["fallback_reason"]
    assert FAKE_KEY not in json.dumps(r, ensure_ascii=False)


def test_one_ai_call_per_day_even_when_asked_again(tmp_path):
    fake = Fake()
    c = ai_client(tmp_path, fake)
    p = play_day(c)
    first = journal(c, p.history).json()
    # A reload sends the same records again (the browser would use its own copy first).
    again = journal(c, json.loads(json.dumps(p.history))).json()
    assert again == first and len(fake.journal_bodies) == 1
    # The same day after a failure is not retried either.
    fake2 = Fake(journal=500)
    c2 = ai_client(tmp_path, fake2)
    p2 = play_day(c2)
    a, b = journal(c2, p2.history).json(), journal(c2, p2.history).json()
    assert a == b and a["by"] == "auto" and len(fake2.journal_bodies) == 1


def test_two_requests_at_once_make_one_call(tmp_path):
    gate = threading.Event()

    def slow(body):
        gate.wait(5)
        return json.dumps({"journal": GOOD_JOURNAL}, ensure_ascii=False)

    fake = Fake(journal=slow)
    c = ai_client(tmp_path, fake)
    p = play_day(c)
    out = []
    threads = [threading.Thread(target=lambda: out.append(journal(c, p.history).json()))
               for _ in range(2)]
    for t in threads:
        t.start()
    gate.set()
    for t in threads:
        t.join(10)
    assert len(out) == 2 and out[0] == out[1] and out[0]["by"] == "ai"
    assert len(fake.journal_bodies) == 1


def test_next_day_gets_its_own_journal(tmp_path):
    fake = Fake()
    c = ai_client(tmp_path, fake)
    p = play_day(c)
    for _ in range(10):
        p.play()
    assert journal(c, p.history, day=1).json()["day"] == 1
    assert journal(c, p.history, day=2).json()["day"] == 2
    assert len(fake.journal_bodies) == 2
    assert "2일차" in fake.journal_bodies[1]["messages"][1]["content"]


def test_ai_input_holds_only_day_facts(tmp_path):
    fake = Fake()
    c = ai_client(tmp_path, fake)
    p = play_day(c, player_id="virtual_user_B")
    journal(c, p.history)
    text = json.dumps(fake.journal_bodies[0]["messages"], ensure_ascii=False)
    leaks = {"virtual_user", "player", "seed", "brightness", "budget", "mood", "tone",
             "target_weakness", "reason", "decider", "fallback", "실제 약점", "가상 사용자",
             "correct_shade", "shade", FAKE_KEY}
    for rec in p.history:
        leaks.add(rec["recommended_shade_id"])
        leaks.update(rec["shelf"])                       # shade ids on the shelf
        leaks.add(rec["decision"]["reason"])             # coach decisions are not facts here
        for cond, value in rec["customer"]["conditions"].items():
            leaks.add(f"{cond} {value}")                 # hidden condition values
            leaks.add(value)
    for leak in leaks:
        assert leak not in text, leak
    seeds_used = {str(rec["seed"]) for rec in p.history}
    numbers = set(day_journal.NUMBER_RE.findall(text))
    assert not seeds_used & numbers


# --- no AI ---------------------------------------------------------------------------

def test_rule_method_never_calls_the_ai(tmp_path):
    fake = Fake()
    coach = AICoach(CONFIG, transport=fake.transport)
    app = create_app(coach_method="rule", ai_coach=coach, new_seed=seeds(),
                     static_dir=tmp_path / "no_dist")
    c = TestClient(app)
    p = play_day(c)
    r = journal(c, p.history).json()
    assert r["by"] == "auto" and r["signature"] == SIGN_AUTO
    assert r["text"] == auto_journal(day_facts(p.history, 1))
    assert fake.requests == []


def test_missing_key_gives_the_memo_without_a_call(tmp_path, monkeypatch):
    monkeypatch.setenv("COACH_METHOD", "ai")
    c = TestClient(create_app(new_seed=seeds(), static_dir=tmp_path / "no_dist"))
    p = play_day(c)
    r = journal(c, p.history).json()
    assert r["by"] == "auto" and "LLM_API_KEY" in r["fallback_reason"]


# --- the coach that picks customers is separate ---------------------------------------

def test_journal_prompt_is_not_the_coach_prompt():
    assert JOURNAL_SYSTEM_PROMPT != SYSTEM_PROMPT
    assert "customer_type" not in JOURNAL_SYSTEM_PROMPT


def test_journal_does_not_change_coach_decisions(tmp_path):
    """Same seeds and answers: the coach's decisions are the same with or without
    journals asked in between."""
    def run(ask_journal):
        fake = Fake()
        c = ai_client(tmp_path / str(ask_journal), fake)
        p = play_day(c)
        if ask_journal:
            journal(c, p.history)
        for _ in range(5):
            p.play()
        coach_bodies = [b for b in fake.requests if not is_journal(b)]
        return [(r["settings"], r["decision"]["decider"], r["decision"]["target_weakness"],
                 r["decision"]["reason"]) for r in p.history], coach_bodies

    with_journal, bodies_a = run(True)
    without, bodies_b = run(False)
    assert with_journal == without
    assert bodies_a == bodies_b
