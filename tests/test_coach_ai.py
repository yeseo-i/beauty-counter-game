"""AI coach (SPEC 11.5) with a fake AI only. No network, no real key, no running server.

Covers: the code-computed summary, every answer case (normal, outside the options,
level_up mismatch, broken JSON, text around JSON, tool once, tool twice, 429 then
success, 429 throughout, timeout, no key), what each case records, that the prompt
never carries virtual-user names, actual weaknesses or scenario names, that a fake
key never reaches records, transcripts or logs, and the web server with COACH_METHOD=ai.
"""
import json
import logging

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.game import coach_ai, coach_rule
from backend.game.coach import coach_view, level_up_for
from backend.game.coach_ai import (
    SYSTEM_PROMPT,
    TOOL_NAME,
    AICoach,
    LLMConfig,
    extract_json,
    read_env_file,
    summarize_history,
)
from backend.game.virtual_users import VIRTUAL_USERS
from experiments import extended, runner
from experiments.fake_llm import FakeLLM, simple_policy
from tests.test_api import CONDITIONS, QUESTION_FOR, Player

FAKE_KEY = "sk-FAKE-test-key-7f3a9c0b1d2e"
CONFIG = LLMConfig("http://fake-llm.invalid/v1", "fake-model", FAKE_KEY)

GOOD = {"customer_type": "가격 민감형", "difficulty": "보통", "hint": False,
        "level_up": False, "target_weakness": "budget", "reason": "예산 질문을 연습해 봐요."}


def j(obj):
    return json.dumps(obj, ensure_ascii=False)


@pytest.fixture(autouse=True)
def no_llm_env(monkeypatch):
    for name in coach_ai.ENV_NAMES + ("COACH_METHOD", "RECORDS_DIR"):
        monkeypatch.delenv(name, raising=False)
    # Never read the project's real .env in tests.
    monkeypatch.setattr(coach_ai, "ENV_FILE", None)


def make_coach(fake, config=CONFIG, sleeps=None):
    sleep = (lambda s: sleeps.append(s)) if sleeps is not None else (lambda s: None)
    return AICoach(config, transport=fake.transport, sleep=sleep)


def one_decision(monkeypatch, fake, config=CONFIG, sleeps=None, user="A", seed=1):
    """Round 1 (start setting) then one AI decision for round 2, through the runner's
    real fallback flow. Returns (round 2 record, round 1 record)."""
    monkeypatch.setitem(runner.METHODS, "ai_coach", runner.ai_method(make_coach(fake, config, sleeps)))
    recs = runner.run_custom_session("ai_coach", seed, "t", rounds=2, start_difficulty="보통",
                                     user_for_round=lambda n, r: user, player=runner.player_id(user))
    return recs[1], recs[0]


def rule_for(first):
    return coach_rule.decide(coach_view([first]), 1, 2)


# --- the summary ----------------------------------------------------------------------

def view_round(n, mistakes=(), ctype="가격 민감형", difficulty="보통", score=100):
    """A coach-view round whose SPEC 9.2 mistakes are exactly `mistakes` (not-asked ones)."""
    weak_to_cond = {"budget": "예산", "brightness": "밝기", "mood": "분위기", "tone": "톤"}
    missing = {weak_to_cond[w] for w in mistakes}
    first = next(c for c in CONDITIONS if c not in missing)
    asked = [c for c in CONDITIONS if c != first and c not in missing]
    return {"round": n,
            "settings": {"customer_type": ctype, "difficulty": difficulty, "hint": False,
                         "level_up": False},
            "first_words_condition": first, "questions": [QUESTION_FOR[c] for c in asked],
            "asked_conditions": asked, "recommended_shade_id": "x", "is_correct": not mistakes,
            "violated_conditions": [], "score": {"recommendation": 60, "questions": 40,
                                                 "total": score}}


def test_summary_counts_total_and_recent():
    h = [view_round(1, ["budget"]), view_round(2, ["budget", "mood"]), view_round(3),
         view_round(4, ["budget"]), view_round(5), view_round(6, ["tone"]), view_round(7)]
    s = summarize_history(h)
    assert s["rounds_played"] == 7
    assert s["mistakes_total"] == {"budget": 3, "brightness": 0, "mood": 1, "tone": 1}
    assert s["recent_range"] == (3, 7)
    assert s["mistakes_recent"] == {"budget": 1, "brightness": 0, "mood": 0, "tone": 1}
    assert s["previous_range"] == (1, 2)
    assert s["mistakes_previous"] == {"budget": 2, "brightness": 0, "mood": 1, "tone": 0}
    assert s["clean_streak"] == 1
    assert s["last_mistake_round"] == {"budget": 4, "brightness": None, "mood": 2, "tone": 6}
    assert [r["mistakes"] for r in s["rounds"]] == [["budget"], ["budget", "mood"], [],
                                                    ["budget"], [], ["tone"], []]


def test_summary_mistakes_moved_to_another_condition():
    h = ([view_round(n, ["budget"]) for n in range(1, 9)]
         + [view_round(n, ["mood"]) for n in range(9, 14)])
    s = summarize_history(h)
    assert s["mistakes_previous"]["budget"] == 5 and s["mistakes_recent"]["budget"] == 0
    assert s["trend"]["budget"] == "사라짐"
    assert s["trend"]["mood"] == "새로 생김"
    assert s["change"] == "옮겨 감: budget → mood"


def test_summary_mistakes_shrinking_then_gone():
    h = [view_round(n, ["budget"]) for n in range(1, 6)] + [view_round(6, ["budget"])] + \
        [view_round(n) for n in range(7, 11)]
    s = summarize_history(h)
    assert s["trend"]["budget"] == "줄어듦"
    assert s["change"] == "줄어듦: budget"
    assert s["clean_streak"] == 4


def test_summary_trend_compares_rates_not_counts():
    # 1 earlier round with a budget mistake vs 5 recent rounds all with it: same rate.
    s = summarize_history([view_round(n, ["budget"]) for n in range(1, 7)])
    assert s["mistakes_previous"]["budget"] == 1 and s["mistakes_recent"]["budget"] == 5
    assert s["trend"]["budget"] == "같음"
    # 2 earlier rounds, 1 of 2 with mood; recent 1 of 5 with mood: fewer per round.
    h = [view_round(1, ["mood"]), view_round(2), view_round(3, ["mood"])] + \
        [view_round(n) for n in range(4, 8)]
    assert summarize_history(h)["trend"]["mood"] == "줄어듦"


def test_summary_without_earlier_window():
    s = summarize_history([view_round(1, ["budget"]), view_round(2)])
    assert s["previous_range"] is None and s["trend"] is None
    assert s["change"] == "비교할 이전 판 없음"


def test_summary_customer_types_sent():
    h = [view_round(1, ctype="톤 확실형"), view_round(2, ctype="가격 민감형"),
         view_round(3, ctype="가격 민감형")]
    s = summarize_history(h)
    assert s["customer_types_total"] == {"가격 민감형": 2, "톤 확실형": 1,
                                         "밝기 까다로움형": 0, "분위기 중시형": 0}


def test_summary_lists_at_most_8_rounds():
    s = summarize_history([view_round(n, ["tone"]) for n in range(1, 26)])
    assert [r["round"] for r in s["rounds"]] == list(range(18, 26))
    assert s["mistakes_total"]["tone"] == 25


def test_prompt_text_states_each_fact_once():
    h = ([view_round(n, ["budget"], difficulty="보통", score=40) for n in range(1, 9)]
         + [view_round(n, ["mood"], ctype="분위기 중시형", difficulty="어려움", score=80)
            for n in range(9, 13)])
    text = coach_ai.user_prompt(h, 13, tool_left=True)
    assert text.splitlines()[0] == "다음 판: 13판. 도구: 1번 남음"
    rows = [line for line in text.splitlines() if line[:1].isdigit()]
    assert rows[0] == "5,가격 민감형,보통,X,X,40,budget"
    assert rows[-1] == "12,분위기 중시형,어려움,X,X,80,mood" and len(rows) == 8
    assert "실수 수 전체 12판: budget 8, brightness 0, mood 4, tone 0" in text
    assert "최근 8~12판: budget 1, brightness 0, mood 4, tone 0" in text
    assert "그전 3~7판: budget 5, brightness 0, mood 0, tone 0" in text
    assert "변화(판당 비율): budget 줄어듦, mood 새로 생김 → 옮겨 감: budget → mood" in text
    assert "마지막 실수 판: budget 8, mood 12" in text
    assert "보낸 손님: 가격 민감형 8, 톤 확실형 0, 밝기 까다로움형 0, 분위기 중시형 4" in text
    assert text.count("어려움") == 4   # only in the table rows


def worst_history(n):
    """Longest prompt text: every round has all four mistakes, hint and level_up on."""
    types = ["밝기 까다로움형", "분위기 중시형"]
    h = []
    for k in range(1, n + 1):
        r = view_round(k, ["budget", "brightness", "mood", "tone"][:3], ctype=types[k % 2],
                       difficulty="어려움", score=100)
        r["first_words_condition"] = "톤"
        r["violated_conditions"] = ["톤"]
        r["settings"].update(hint=True, level_up=True)
        h.append(r)
    return h


@pytest.mark.parametrize("n", [1, 5, 9, 10, 15, 20, 1000])
def test_prompt_at_most_3000_characters_per_request(n):
    h = worst_history(n)
    first = len(SYSTEM_PROMPT) + len(coach_ai.user_prompt(h, n + 1, tool_left=True))
    tool_request = j({"tool": TOOL_NAME, "round": n})
    second = (len(SYSTEM_PROMPT) + len(coach_ai.user_prompt(h, n + 1, tool_left=True))
              + len(tool_request)
              + len(coach_ai.tool_result_message(coach_ai.round_detail(h, n))))
    assert first <= coach_ai.PROMPT_LIMIT and second <= coach_ai.PROMPT_LIMIT, (first, second)


def test_summary_matches_rule_coach_counts_on_real_rounds():
    recs = runner.run_session("rule_coach", "C", 4, "x")
    for k in range(1, len(recs)):
        view = coach_view(recs[:k])
        assert summarize_history(view)["mistakes_recent"] == coach_rule.mistake_counts(view)


# --- reading answers ----------------------------------------------------------------------

def test_extract_json_plain_and_wrapped():
    assert extract_json(j(GOOD)) == (GOOD, False)
    wrapped = f"좋아요. 결정입니다:\n```json\n{j(GOOD)}\n```\n도움이 되길!"
    assert extract_json(wrapped) == (GOOD, True)
    with pytest.raises(ValueError):
        extract_json('{"customer_type": "가격 민감형", "difficulty": ')
    with pytest.raises(ValueError):
        extract_json("")


# --- each answer case through the runner's fallback flow -------------------------------

def test_normal_decision(monkeypatch):
    fake = FakeLLM(script=[j(GOOD)])
    rec, _ = one_decision(monkeypatch, fake)
    d, t = rec["decision"], rec["decision"]["ai_trace"]
    assert d["decider"] == "ai" and d["target_weakness"] == "budget"
    assert d["reason"] == GOOD["reason"] and d["ai_original"] is None and d["invalid_reasons"] is None
    assert rec["settings"] == {k: GOOD[k] for k in ("customer_type", "difficulty", "hint", "level_up")}
    assert t["ai_calls"] == 1 and t["http_requests"] == 1 and t["tool_used"] is False
    assert t["raw_response"] is None and t["fallback_reason"] is None and t["error"] is None
    assert isinstance(t["elapsed_ms"], int) and t["prompt_chars"] > 0
    body = fake.requests[0]
    assert body["model"] == "fake-model" and body["temperature"] == 0
    assert body["response_format"] == {"type": "json_object"}
    assert [m["role"] for m in body["messages"]] == ["system", "user"]
    assert fake.headers[0]["authorization"] == f"Bearer {FAKE_KEY}"


def assert_fell_back(rec, first, reason_part):
    d, t = rec["decision"], rec["decision"]["ai_trace"]
    expected = rule_for(first)
    assert d["decider"] == "fallback"
    assert rec["settings"]["customer_type"] == expected["customer_type"]
    assert rec["settings"]["difficulty"] == expected["difficulty"]
    assert d["target_weakness"] == expected["target_weakness"] and d["reason"] == expected["reason"]
    assert reason_part in t["fallback_reason"], t["fallback_reason"]
    assert d["invalid_reasons"]
    return d, t


def test_value_outside_options(monkeypatch):
    bad = dict(GOOD, customer_type="아무 손님", target_weakness="price")
    rec, first = one_decision(monkeypatch, FakeLLM(script=[j(bad)]))
    d, t = assert_fell_back(rec, first, "보기 밖의 답")
    assert d["ai_original"] == bad
    assert any("customer_type" in w for w in d["invalid_reasons"])
    assert any("target_weakness" in w for w in d["invalid_reasons"])
    assert t["raw_response"] == j(bad) and t["ai_calls"] == 1


def test_level_up_mismatch(monkeypatch):
    bad = dict(GOOD, difficulty="어려움", level_up=False)   # 보통 -> 어려움 needs level_up true
    rec, first = one_decision(monkeypatch, FakeLLM(script=[j(bad)]))
    d, t = assert_fell_back(rec, first, "level_up")
    assert d["ai_original"] == bad and t["raw_response"] == j(bad)


def test_broken_json(monkeypatch):
    broken = '{"customer_type": "가격 민감형", "difficulty": "보통", hint: false'
    rec, first = one_decision(monkeypatch, FakeLLM(script=[broken]))
    d, t = assert_fell_back(rec, first, "JSON으로 읽지 못함")
    assert d["ai_original"] is None and t["raw_response"] == broken


def test_text_around_json_is_accepted(monkeypatch):
    text = f"다음 판 결정입니다.\n```json\n{j(GOOD)}\n```\n예산 연습이 필요해 보여요."
    rec, _ = one_decision(monkeypatch, FakeLLM(script=[text]))
    t = rec["decision"]["ai_trace"]
    assert rec["decision"]["decider"] == "ai" and t["json_extracted"] is True
    assert t["raw_response"] is None


def test_tool_used_once(monkeypatch):
    fake = FakeLLM(script=[j({"tool": TOOL_NAME, "round": 1}), j(GOOD)])
    rec, first = one_decision(monkeypatch, fake)
    t = rec["decision"]["ai_trace"]
    assert rec["decision"]["decider"] == "ai"
    assert t["ai_calls"] == 2 and t["http_requests"] == 2
    assert t["tool_used"] is True and t["tool_round"] == 1
    second = fake.requests[1]["messages"]
    assert [m["role"] for m in second] == ["system", "user", "assistant", "user"]
    view = coach_view([first])[0]
    sc = view["score"]
    tool_text = second[3]["content"]
    assert tool_text.startswith(f"도구 결과: 1판: 첫마디 {view['first_words_condition']} / ")
    assert f"점수 {sc['recommendation']}+{sc['questions']}={sc['total']}" in tool_text
    assert view["recommended_shade_id"] in tool_text
    assert "도구는 다 썼다" in tool_text


def test_tool_wanted_twice(monkeypatch):
    tool = j({"tool": TOOL_NAME, "round": 1})
    fake = FakeLLM(script=[tool, tool])
    rec, first = one_decision(monkeypatch, fake)
    d, t = assert_fell_back(rec, first, "도구를 두 번")
    assert len(fake.requests) == 2 and t["ai_calls"] == 2 and t["tool_used"] is True
    assert t["raw_response"] == tool and d["ai_original"] is None


def test_rate_limited_then_success(monkeypatch):
    sleeps = []
    fake = FakeLLM(script=[429, j(GOOD)])
    rec, _ = one_decision(monkeypatch, fake, sleeps=sleeps)
    t = rec["decision"]["ai_trace"]
    assert rec["decision"]["decider"] == "ai"
    assert t["ai_calls"] == 1 and t["http_requests"] == 2 and sleeps == [1.0]


def test_rate_limit_retry_after_is_capped(monkeypatch):
    sleeps = []
    fake = FakeLLM(script=[httpx.Response(429, headers={"Retry-After": "60"}), j(GOOD)])
    rec, _ = one_decision(monkeypatch, fake, sleeps=sleeps)
    assert rec["decision"]["decider"] == "ai" and sleeps == [coach_ai.MAX_RETRY_WAIT]


UNAVAILABLE = [
    # (script, config, expected words in the reason, kind, HTTP requests, sleeps)
    ([429, 429, 429], CONFIG, "429", coach_ai.RATE_LIMIT, 3, [1.0, 2.0]),
    ([httpx.ReadTimeout("no answer")], CONFIG, "시간 초과", coach_ai.TIMEOUT, 1, []),
    ([httpx.ConnectError("down")], CONFIG, "연결 실패", coach_ai.CONNECTION, 1, []),
    ([500], CONFIG, "HTTP 500", coach_ai.HTTP_STATUS, 1, []),
    ([], LLMConfig("http://x/v1", "m", ""), "LLM_API_KEY", coach_ai.NOT_CONFIGURED, 0, []),
]


@pytest.mark.parametrize("script,config,words,kind,requests,waits", UNAVAILABLE)
def test_experiment_stops_when_ai_unavailable(monkeypatch, script, config, words, kind,
                                              requests, waits):
    sleeps = []
    fake = FakeLLM(script=script)
    with pytest.raises(runner.ExperimentStopped, match=words):
        one_decision(monkeypatch, fake, config=config, sleeps=sleeps)
    assert len(fake.requests) == requests and sleeps == waits


@pytest.mark.parametrize("script,config,words,kind,requests,waits", UNAVAILABLE)
def test_fallback_when_ai_unavailable_and_not_stopping(monkeypatch, script, config, words,
                                                       kind, requests, waits):
    """What the web server does (and an experiment Method with stop_on_unavailable=False)."""
    coach = AICoach(config, transport=FakeLLM(script=script).transport, sleep=lambda s: None)
    monkeypatch.setitem(runner.METHODS, "ai_coach",
                        runner.ai_method(coach, stop_on_unavailable=False))
    recs = runner.run_custom_session("ai_coach", 1, "t", rounds=2, start_difficulty="보통",
                                     user_for_round=lambda n, r: "A", player="p")
    d, t = assert_fell_back(recs[1], recs[0], words)
    assert t["error_kind"] == kind and t["http_requests"] == requests
    assert d["ai_original"] is None


# --- experiments wait and retry a 503 or a timeout (30 s, 2 min, 5 min), then stop ----

WAITS = list(coach_ai.EXPERIMENT_UNAVAILABLE_WAITS)


def experiment_decision(monkeypatch, fake, sleeps):
    coach = AICoach(CONFIG, transport=fake.transport, sleep=sleeps.append,
                    unavailable_waits=coach_ai.EXPERIMENT_UNAVAILABLE_WAITS)
    monkeypatch.setitem(runner.METHODS, "ai_coach", runner.ai_method(coach))
    return runner.run_custom_session("ai_coach", 1, "t", rounds=2, start_difficulty="보통",
                                     user_for_round=lambda n, r: "A", player="p")[1]


def test_experiment_waits_are_30s_2min_5min():
    assert coach_ai.EXPERIMENT_UNAVAILABLE_WAITS == (30.0, 120.0, 300.0)


@pytest.mark.parametrize("failure", [503, httpx.ReadTimeout("no answer")])
@pytest.mark.parametrize("failures", [1, 2, 3])
def test_experiment_retries_503_and_timeout_then_succeeds(monkeypatch, failure, failures):
    sleeps = []
    fake = FakeLLM(script=[failure] * failures + [j(GOOD)])
    rec = experiment_decision(monkeypatch, fake, sleeps)
    t = rec["decision"]["ai_trace"]
    assert rec["decision"]["decider"] == "ai" and t["error_kind"] is None
    assert sleeps == WAITS[:failures]
    assert t["ai_calls"] == 1 and t["http_requests"] == failures + 1 == len(fake.requests)


@pytest.mark.parametrize("failure,words,kind", [
    (503, "HTTP 503", coach_ai.HTTP_STATUS),
    (httpx.ReadTimeout("no answer"), "시간 초과", coach_ai.TIMEOUT),
])
def test_experiment_stops_after_three_retries(monkeypatch, failure, words, kind):
    sleeps = []
    fake = FakeLLM(script=[failure] * 4)
    with pytest.raises(runner.ExperimentStopped, match=f"{words}.*3번 기다렸다"):
        experiment_decision(monkeypatch, fake, sleeps)
    assert sleeps == WAITS and len(fake.requests) == 4
    assert kind in coach_ai.STOP_KINDS


def test_experiment_retry_budget_is_shared_by_503_and_timeout(monkeypatch):
    sleeps = []
    fake = FakeLLM(script=[503, httpx.ReadTimeout("x"), 503, httpx.ReadTimeout("x")])
    with pytest.raises(runner.ExperimentStopped, match="시간 초과"):
        experiment_decision(monkeypatch, fake, sleeps)
    assert sleeps == WAITS and len(fake.requests) == 4


def test_experiment_429_keeps_its_own_short_retries(monkeypatch):
    sleeps = []
    fake = FakeLLM(script=[429, 503, 429, j(GOOD)])
    rec = experiment_decision(monkeypatch, fake, sleeps)
    assert rec["decision"]["decider"] == "ai" and sleeps == [1.0, 30.0, 2.0]


@pytest.mark.parametrize("failure,words", [(500, "HTTP 500"),
                                           (httpx.ConnectError("down"), "연결 실패")])
def test_experiment_does_not_retry_other_failures(monkeypatch, failure, words):
    sleeps = []
    fake = FakeLLM(script=[failure, j(GOOD)])
    with pytest.raises(runner.ExperimentStopped, match=words):
        experiment_decision(monkeypatch, fake, sleeps)
    assert sleeps == [] and len(fake.requests) == 1


def test_experiment_coach_from_settings_waits_server_coach_does_not(monkeypatch):
    for name, value in (("LLM_BASE_URL", "http://x/v1"), ("LLM_MODEL", "m"),
                        ("LLM_API_KEY", FAKE_KEY)):
        monkeypatch.setenv(name, value)
    assert runner.LazyAICoach().coach.unavailable_waits == coach_ai.EXPERIMENT_UNAVAILABLE_WAITS
    assert AICoach.from_env().unavailable_waits == ()   # what backend/app.py makes


@pytest.mark.parametrize("failure", [503, httpx.ReadTimeout("no answer")])
def test_server_falls_back_at_once_on_503_and_timeout(tmp_path, failure):
    sleeps = []
    fake = FakeLLM(script=[failure, j(GOOD)])
    coach = AICoach(CONFIG, transport=fake.transport, sleep=sleeps.append)   # as from_env()
    app = create_app(coach_method="ai", ai_coach=coach, records_dir=tmp_path / "records",
                     static_dir=tmp_path / "no_dist")
    p = Player(TestClient(app))
    p.play()
    *_, res = p.play()
    memo = res["coach_memo"]["decision"]
    assert memo["decided_by"] == "fallback"
    assert sleeps == [] and len(fake.requests) == 1


@pytest.mark.parametrize("script,words", [
    ([j(dict(GOOD, difficulty="최상"))], "보기 밖의 답"),
    (['{"customer_type": '], "JSON으로 읽지 못함"),
    ([j({"tool": TOOL_NAME, "round": 1})] * 2, "도구를 두 번"),
])
def test_experiment_keeps_falling_back_on_bad_answers(monkeypatch, script, words):
    rec, first = one_decision(monkeypatch, FakeLLM(script=script))
    assert_fell_back(rec, first, words)


def test_json_mode_off_sends_no_response_format(monkeypatch):
    fake = FakeLLM(script=[j(GOOD)])
    cfg = LLMConfig("http://x/v1", "m", FAKE_KEY, json_mode=False)
    rec, _ = one_decision(monkeypatch, fake, config=cfg)
    assert rec["decision"]["decider"] == "ai" and "response_format" not in fake.requests[0]


# --- what the AI is told ----------------------------------------------------------------

PROMPT_LEAKS = (["virtual_user", "scenario", "player_id", "run_id", "seed", "actual_weakness",
                 "실제 약점", "가상 사용자", "rule_coach", "ai_coach", "leak-run"]
                + [u.description for u in VIRTUAL_USERS.values()]
                + [s.title for s in extended.SCENARIOS.values()]
                + list(extended.SCENARIOS)
                + [runner.player_id(u) for u in VIRTUAL_USERS]
                + [extended.player_id(s) for s in extended.SCENARIOS])


def test_prompt_and_summary_hold_no_user_weakness_or_scenario(monkeypatch, tmp_path):
    fake = FakeLLM()
    monkeypatch.setitem(runner.METHODS, "ai_coach", runner.ai_method(make_coach(fake)))
    runner.run_experiment(["ai_coach"], "leak-run", seeds=(2,), runs_dir=tmp_path)
    extended.run_extended(["ai_coach"], "leak-run-ext", seeds=(2,), runs_dir=tmp_path)
    assert len(fake.requests) >= 3 * 14 + 3 * 19
    for body in fake.requests:
        text = json.dumps(body, ensure_ascii=False)
        for leak in PROMPT_LEAKS:
            assert leak not in text, leak
    for leak in PROMPT_LEAKS:
        assert leak not in SYSTEM_PROMPT, leak


def test_prompt_has_goals_options_and_no_experiment_details():
    for part in ("반복되는 약점", "옮겨 가면", "난이도를 올려", "짧은 한국어",
                 "가격 민감형", "톤 확실형", "밝기 까다로움형", "분위기 중시형",
                 "쉬움", "보통", "어려움", "budget", "brightness", "mood", "tone", "none",
                 TOOL_NAME, "JSON"):
        assert part in SYSTEM_PROMPT, part
    for experiment_detail in ("9판", "20판", "15판", "3번 만난"):
        assert experiment_detail not in SYSTEM_PROMPT


def test_ai_input_is_coach_view_only(monkeypatch):
    seen = []
    coach = make_coach(FakeLLM())
    real = coach.decide

    def spy(*args, **kwargs):
        seen.append((args, kwargs))
        return real(*args, **kwargs)

    monkeypatch.setattr(coach, "decide", spy)
    monkeypatch.setitem(runner.METHODS, "ai_coach", runner.ai_method(coach))
    runner.run_session("ai_coach", "B", 3, "x")
    assert len(seen) == 14
    for args, kwargs in seen:
        history, seed, next_round = args
        assert kwargs == {} and next_round == len(history) + 1


# --- the key never leaks --------------------------------------------------------------------

def leaky_policy():
    """Every 4th request answers 401 with the request's Authorization header echoed back,
    every 7th times out; the rest use simple_policy."""
    n = {"i": 0}

    def answer(body):
        n["i"] += 1
        if n["i"] % 4 == 0:
            return httpx.Response(401, text=f"invalid api key: Bearer {FAKE_KEY}")
        if n["i"] % 7 == 0:
            return httpx.ReadTimeout(f"timed out (key {FAKE_KEY})")
        return simple_policy(body)
    return answer


def test_key_never_in_records_transcript_or_logs(monkeypatch, tmp_path, caplog, capsys):
    caplog.set_level(logging.DEBUG)
    fake = FakeLLM(policy=leaky_policy())
    coach = make_coach(fake)
    assert FAKE_KEY not in repr(coach.config) and FAKE_KEY not in j(coach.status())
    monkeypatch.setitem(runner.METHODS, "ai_coach",
                        runner.ai_method(coach, stop_on_unavailable=False))
    recs = runner.run_experiment(["ai_coach"], "keycheck", users=("A",), seeds=(1, 2),
                                 runs_dir=tmp_path)
    deciders = {r["decision"]["decider"] for r in recs if r["round"] > 1}
    assert deciders == {"ai", "fallback"}       # both paths ran
    assert all(h["authorization"] == f"Bearer {FAKE_KEY}" for h in fake.headers)
    files = list(tmp_path.iterdir())
    assert {f.name for f in files} == {"keycheck.jsonl", "keycheck.meta.json",
                                       "keycheck_ai_transcript.jsonl"}
    for f in files:
        text = f.read_text(encoding="utf-8")
        assert FAKE_KEY not in text and "sk-FAKE" not in text, f.name
    assert "[REDACTED]" in (tmp_path / "keycheck_ai_transcript.jsonl").read_text(encoding="utf-8")
    out = capsys.readouterr()
    assert FAKE_KEY not in out.out + out.err
    assert caplog.records and FAKE_KEY not in caplog.text


def test_transcript_has_every_request_and_links_to_records(monkeypatch, tmp_path):
    fake = FakeLLM(script=None)
    monkeypatch.setitem(runner.METHODS, "ai_coach", runner.ai_method(make_coach(fake)))
    recs = runner.run_experiment(["ai_coach"], "tr", users=("C",), seeds=(5,), runs_dir=tmp_path)
    lines = [json.loads(x) for x in
             (tmp_path / "tr_ai_transcript.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(lines) == len(fake.requests)
    assert sum(r["decision"]["ai_trace"]["http_requests"] for r in recs[1:]) == len(lines)
    for line, body in zip(lines, fake.requests):
        assert line["request"] == body and line["status"] == 200 and "response" in line
        assert "headers" not in line and "authorization" not in j(line).lower()
    ids = {r["decision"]["ai_trace"]["transcript_id"] for r in recs[1:]}
    assert ids == {line["transcript_id"] for line in lines}


# --- settings ----------------------------------------------------------------------------

def test_env_file_reads_only_llm_names(tmp_path):
    f = tmp_path / ".env"
    f.write_text("# c\nOPENROUTER_API_KEY=other\nLLM_BASE_URL=http://a/v1/\n"
                 "export LLM_MODEL=\"m-1\"\nLLM_API_KEY=sk-file\nLLM_TIMEOUT=7\n", encoding="utf-8")
    assert read_env_file(f) == {"LLM_BASE_URL": "http://a/v1/", "LLM_MODEL": "m-1",
                                "LLM_API_KEY": "sk-file", "LLM_TIMEOUT": "7"}
    cfg = LLMConfig.load(env={"LLM_MODEL": "m-env"}, env_file=f)
    assert (cfg.base_url, cfg.model, cfg.api_key, cfg.timeout) == ("http://a/v1", "m-env", "sk-file", 7.0)
    assert cfg.ready and "sk-file" not in repr(cfg)


def test_missing_settings_are_named_not_shown(tmp_path):
    cfg = LLMConfig.load(env={"LLM_MODEL": "m"}, env_file=tmp_path / "none")
    assert cfg.missing == ["LLM_BASE_URL", "LLM_API_KEY"] and not cfg.ready
    status = AICoach(cfg).status()
    assert status["ready"] is False and "LLM_API_KEY" in status["note"]


# --- the web server ---------------------------------------------------------------------------

def ai_app(tmp_path, fake=None, config=CONFIG):
    coach = AICoach(config, transport=(fake or FakeLLM()).transport, sleep=lambda s: None)
    return create_app(coach_method="ai", ai_coach=coach, records_dir=tmp_path / "records",
                      static_dir=tmp_path / "no_dist")


def test_server_with_ai_coach(tmp_path):
    fake = FakeLLM(script=[j(dict(GOOD, reason="예산을 꼭 물어보세요."))])
    c = TestClient(ai_app(tmp_path, fake))
    assert c.get("/api/config").json() == {"coach_method": "ai", "ai": AICoach(CONFIG).status()}
    p = Player(c)
    p.play()
    *_, res = p.play()
    memo = res["coach_memo"]["decision"]
    assert memo["decided_by"] == "ai" and memo["fallback_reason"] is None
    assert memo["reason"] == "예산을 꼭 물어보세요."
    rec = res["record"]
    assert rec["method"] == "ai_coach" and rec["decision"]["ai_trace"]["ai_calls"] == 1
    text = (tmp_path / "records" / "plays.jsonl").read_text(encoding="utf-8")
    assert FAKE_KEY not in text


def test_server_ai_answer_outside_options_falls_back(tmp_path):
    fake = FakeLLM(script=[j(dict(GOOD, difficulty="최상"))])
    p = Player(TestClient(ai_app(tmp_path, fake)))
    p.play()
    *_, res = p.play()
    memo = res["coach_memo"]["decision"]
    assert memo["decided_by"] == "fallback" and "보기 밖의 답" in memo["fallback_reason"]
    assert res["record"]["decision"]["ai_original"]["difficulty"] == "최상"


def test_server_starts_without_key_and_says_so(tmp_path, monkeypatch):
    monkeypatch.setenv("COACH_METHOD", "ai")
    app = create_app(static_dir=tmp_path / "no_dist", records_dir=tmp_path / "records")
    c = TestClient(app)
    cfg = c.get("/api/config").json()
    assert cfg["coach_method"] == "ai" and cfg["ai"]["ready"] is False
    assert "LLM_API_KEY" in cfg["ai"]["note"]
    p = Player(c)
    p.play()
    *_, res = p.play()
    memo = res["coach_memo"]["decision"]
    assert memo["decided_by"] == "fallback" and "LLM_API_KEY" in memo["fallback_reason"]
    assert res["record"]["decision"]["ai_trace"]["http_requests"] == 0


def test_server_responses_never_hold_the_key(tmp_path):
    fake = FakeLLM(policy=leaky_policy())
    c = TestClient(ai_app(tmp_path, fake))
    p = Player(c)
    seen = [j(c.get("/api/config").json())]
    for _ in range(6):
        rnd, *_, res = p.play()
        seen += [j(rnd), j(res)]
    assert {r["decision"]["decider"] for r in p.history[1:]} >= {"fallback"}
    for text in seen:
        assert FAKE_KEY not in text
    assert FAKE_KEY not in (tmp_path / "records" / "plays.jsonl").read_text(encoding="utf-8")


def test_count_calls_matches_requests(monkeypatch, tmp_path):
    from experiments.ai_calls import count_calls
    fake = FakeLLM()
    monkeypatch.setitem(runner.METHODS, "ai_coach", runner.ai_method(make_coach(fake)))
    recs = runner.run_experiment(["ai_coach"], "cnt", users=("A", "B"), seeds=(1,), runs_dir=tmp_path)
    c = count_calls(recs)
    assert c["decisions"] == 2 * 14
    assert c["ai_calls"] == c["http_requests"] == len(fake.requests)
    assert c["ai_calls"] == c["decisions"] + c["tool_used"] and c["fallbacks"] == 0


@pytest.mark.parametrize("script,words", [
    ([429, 429, 429], "429"),
    ([httpx.ReadTimeout("no answer")], "시간 초과"),
])
def test_server_falls_back_when_ai_unavailable(tmp_path, script, words):
    """The web server never stops: an unavailable AI service falls back to the rule coach."""
    p = Player(TestClient(ai_app(tmp_path, FakeLLM(script=script))))
    p.play()
    *_, res = p.play()
    memo = res["coach_memo"]["decision"]
    assert memo["decided_by"] == "fallback" and words in memo["fallback_reason"]
