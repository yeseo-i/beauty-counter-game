"""Decision checker (SPEC 11), rule coach (SPEC 12) and random method (SPEC 13.2)."""
import pytest

from backend.game import coach_random, coach_rule
from backend.game import rng as rngmod
from backend.game.coach import validate_decision

TYPES = ["가격 민감형", "톤 확실형", "밝기 까다로움형", "분위기 중시형"]


def h(rnd, total, difficulty="보통", first="톤", asked=("밝기", "분위기", "예산"), violated=()):
    """One coach-view round. Default: no mistakes."""
    return {"round": rnd,
            "settings": {"customer_type": "톤 확실형", "difficulty": difficulty,
                         "hint": False, "level_up": False},
            "first_words_condition": first, "questions": [], "asked_conditions": list(asked),
            "recommended_shade_id": "x", "is_correct": not violated,
            "violated_conditions": list(violated),
            "score": {"recommendation": 0, "questions": 0, "total": total}}


def valid_decision(**kw):
    d = {"customer_type": "가격 민감형", "difficulty": "보통", "hint": False,
         "level_up": False, "target_weakness": "budget", "reason": "테스트"}
    d.update(kw)
    return d


# --- checker (SPEC 11.3) -------------------------------------------------------

def test_valid_decision_passes():
    assert validate_decision(valid_decision(), "보통") == (True, [])


def test_type_not_matching_target_is_allowed():
    ok, _ = validate_decision(valid_decision(customer_type="톤 확실형", target_weakness="budget"), "보통")
    assert ok


@pytest.mark.parametrize("key,value", [
    ("customer_type", "충동구매형"),
    ("difficulty", "매우 어려움"),
    ("hint", "false"),
    ("hint", 0),
    ("level_up", None),
    ("target_weakness", "price"),
    ("target_weakness", "예산"),
    ("reason", ""),
    ("reason", "   "),
    ("reason", "가" * 201),
    ("reason", 3),
])
def test_out_of_options_is_invalid(key, value):
    ok, reasons = validate_decision(valid_decision(**{key: value}), "보통")
    assert not ok and any(key in r for r in reasons)


def test_missing_or_extra_key_is_invalid():
    d = valid_decision()
    del d["reason"]
    assert not validate_decision(d, "보통")[0]
    assert not validate_decision(valid_decision(confidence=0.9), "보통")[0]
    assert not validate_decision("어려움으로 올리세요", "보통")[0]


@pytest.mark.parametrize("previous,difficulty,level_up", [
    ("보통", "어려움", False),   # went up one step but level_up false
    ("보통", "보통", True),      # same level but level_up true
    ("어려움", "어려움", True),  # cannot go higher: kept, so level_up must be false
    ("쉬움", "어려움", True),    # two steps is not "one step higher"
    ("어려움", "보통", True),    # went down
])
def test_level_up_mismatch_is_invalid(previous, difficulty, level_up):
    ok, reasons = validate_decision(valid_decision(difficulty=difficulty, level_up=level_up), previous)
    assert not ok and any("level_up" in r for r in reasons)


@pytest.mark.parametrize("previous,difficulty,level_up", [
    ("쉬움", "보통", True), ("보통", "어려움", True), ("보통", "쉬움", False), ("쉬움", "어려움", False),
])
def test_level_up_consistent_is_valid(previous, difficulty, level_up):
    assert validate_decision(valid_decision(difficulty=difficulty, level_up=level_up), previous)[0]


# --- rule coach (SPEC 12) ------------------------------------------------------

def test_tie_order_budget_brightness_mood_tone():
    # one round: 예산 and 밝기 not asked (first words 톤, only 분위기 asked) -> tie budget = brightness
    d = coach_rule.decide([h(1, 60, asked=("분위기",))], 1, 2)
    assert d["target_weakness"] == "budget" and d["customer_type"] == "가격 민감형"
    d = coach_rule.decide([h(1, 60, asked=("예산",))], 1, 2)  # brightness = mood
    assert d["target_weakness"] == "brightness" and d["customer_type"] == "밝기 까다로움형"
    d = coach_rule.decide([h(1, 60, first="밝기", asked=("예산",))], 1, 2)  # mood = tone
    assert d["target_weakness"] == "mood" and d["customer_type"] == "분위기 중시형"
    d = coach_rule.decide([h(1, 60, first="밝기", asked=("예산", "분위기"))], 1, 2)  # tone only
    assert d["target_weakness"] == "tone" and d["customer_type"] == "톤 확실형"


def test_most_mistakes_wins_over_tie_order():
    hist = [h(1, 60, violated=("밝기",)), h(2, 60, violated=("밝기",)), h(3, 60, violated=("예산",))]
    assert coach_rule.decide(hist, 1, 4)["target_weakness"] == "brightness"


def test_violated_and_not_asked_counts_once():
    # 예산 not asked AND violated in the same round = 1 mistake; 밝기 violated in 2 rounds = 2
    hist = [h(1, 20, asked=("밝기", "분위기"), violated=("예산",)),
            h(2, 60, violated=("밝기",)), h(3, 60, violated=("밝기",))]
    counts = coach_rule.mistake_counts(hist)
    assert counts == {"budget": 1, "brightness": 2, "mood": 0, "tone": 0}


def test_only_last_five_rounds_count_for_mistakes():
    old = [h(i, 60, violated=("예산",)) for i in range(1, 4)]       # rounds 1-3: budget
    recent = [h(i, 60, violated=("분위기",)) for i in range(4, 6)]  # rounds 4-5: mood
    clean = [h(i, 60) for i in range(6, 9)]                          # rounds 6-8
    hist = old + recent + clean                                       # last 5 = rounds 4..8
    assert coach_rule.mistake_counts(hist) == {"budget": 0, "brightness": 0, "mood": 2, "tone": 0}


def test_short_history_uses_rounds_available():
    # 2 rounds: average of 2 (85, 90) = 87.5 >= 80 -> up
    d = coach_rule.decide([h(1, 85), h(2, 90)], 1, 3)
    assert d["difficulty"] == "어려움" and d["level_up"] is True
    # 1 round: average of 1
    d = coach_rule.decide([h(1, 49)], 1, 2)
    assert d["difficulty"] == "쉬움" and d["level_up"] is False


def test_average_uses_last_three_only():
    # last 3 = 100, 100, 40 -> 80 -> up; the first round's 0 is ignored
    hist = [h(1, 0), h(2, 100), h(3, 100), h(4, 40)]
    assert coach_rule.decide(hist, 1, 5)["difficulty"] == "어려움"


@pytest.mark.parametrize("scores,previous,expected,level_up", [
    ([80, 80, 80], "보통", "어려움", True),   # exactly 80 -> up
    ([79, 80, 80], "보통", "보통", False),    # 79.67 -> keep
    ([50, 50, 50], "보통", "보통", False),    # exactly 50 -> keep
    ([49, 50, 50], "보통", "쉬움", False),    # 49.67 -> down
    ([100, 100, 100], "어려움", "어려움", False),  # top: keep
    ([0, 0, 0], "쉬움", "쉬움", False),       # bottom: keep
    ([100, 100, 100], "쉬움", "보통", True),
])
def test_difficulty_steps_and_ends(scores, previous, expected, level_up):
    hist = [h(i + 1, s, difficulty=previous) for i, s in enumerate(scores)]
    d = coach_rule.decide(hist, 1, 4)
    assert (d["difficulty"], d["level_up"]) == (expected, level_up)


@pytest.mark.parametrize("last,hint", [(49, True), (50, False), (0, True), (100, False)])
def test_hint_from_previous_score(last, hint):
    hist = [h(1, 100), h(2, 100), h(3, last)]
    assert coach_rule.decide(hist, 1, 4)["hint"] is hint


def test_no_mistakes_target_none_type_from_its_own_stream():
    hist = [h(1, 100), h(2, 100)]
    for seed in range(1, 21):
        d = coach_rule.decide(hist, seed, 3)
        assert d["target_weakness"] == "none"
        expected = rngmod.make_rng(seed, 3, rngmod.RULE_COACH_TYPE).choice(TYPES)
        assert d["customer_type"] == expected
    picks = {coach_rule.decide(hist, s, 3)["customer_type"] for s in range(1, 41)}
    assert len(picks) > 1


def test_rule_coach_decisions_pass_checker():
    hist = [h(1, 30, asked=("분위기",), violated=("예산", "밝기"))]
    d = coach_rule.decide(hist, 1, 2)
    assert validate_decision(d, "보통") == (True, [])


def test_rule_coach_needs_history():
    with pytest.raises(ValueError):
        coach_rule.decide([], 1, 1)


# --- random method (SPEC 13.2) -------------------------------------------------

def test_random_method():
    seen = set()
    for seed in range(1, 61):
        hist = [h(1, 50, difficulty="보통")]
        d = coach_random.decide(hist, seed, 2)
        assert d["target_weakness"] == "none" and d["reason"] == "무작위"
        assert validate_decision(d, "보통") == (True, [])
        assert d == coach_random.decide(hist, seed, 2)
        rng = rngmod.make_rng(seed, 2, rngmod.RANDOM_METHOD)
        assert (d["customer_type"], d["difficulty"], d["hint"]) == (
            rng.choice(TYPES), rng.choice(["쉬움", "보통", "어려움"]), rng.choice([True, False]))
        seen.add((d["difficulty"], d["level_up"]))
    assert ("어려움", True) in seen and ("쉬움", False) in seen and ("보통", False) in seen


# --- SPEC 12.4 reason sentences: the decisions do not change -----------------------

import json
import re
from pathlib import Path

from backend.game.coach import MAX_REASON_LENGTH, WEAKNESSES

DECISIONS_V1_13 = Path(__file__).with_name("rule_coach_decisions_v1_13.json")


def rule_sessions():
    """Every rule-coach session of the comparison (SPEC 13) and extended (SPEC 17) experiments."""
    from experiments import extended, runner
    for u in runner.USERS:
        for seed in runner.SEEDS:
            yield f"{u}/{seed}", runner.run_session("rule_coach", u, seed, "test")
    for sc in extended.SCENARIOS:
        for seed in extended.SEEDS:
            yield f"{sc}/{seed}", extended.run_scenario("rule_coach", sc, seed, "test")


def test_decisions_same_as_before_reason_rewrite():
    """Snapshot taken with the v1.13 rule coach (before the reason rewrite), experiment seeds."""
    before = json.loads(DECISIONS_V1_13.read_text(encoding="utf-8"))["sessions"]
    now = {}
    for key, records in rule_sessions():
        now[key] = [[r["round"], r["settings"]["customer_type"], r["settings"]["difficulty"],
                     r["settings"]["hint"], r["settings"]["level_up"],
                     r["decision"]["target_weakness"]]
                    for r in records if r["round"] > 1]
    assert sum(len(v) for v in before.values()) == 990
    assert now == before


def test_reason_is_plain_korean():
    english = re.compile(r"[A-Za-z]")
    for _, records in rule_sessions():
        for r in records[1:]:
            reason = r["decision"]["reason"]
            assert 0 < len(reason) <= MAX_REASON_LENGTH
            assert not english.search(reason), reason
            assert "→" not in reason and ";" not in reason, reason
            assert not any(w in reason for w in WEAKNESSES), reason


@pytest.mark.parametrize("hist,words", [
    # one round, 밝기 hidden and not asked, 40 points: lower + hint
    ([h(1, 40, asked=("분위기", "예산"))],
     ["지난 판에서 밝기 조건을 놓쳤어요.", "밝기에 까다로운 손님", "쉬움으로 낮췄어요. 힌트도 켰어요."]),
    # three good rounds, no mistakes
    ([h(1, 90), h(2, 80), h(3, 100)],
     ["최근 3판 동안 놓친 조건이 없어요.", "무작위", "평균이 90점으로 높아서 난이도를 어려움으로 올렸어요."]),
    # already hard, high score
    ([h(1, 90, difficulty="어려움")], ["이미 가장 어려운 난이도라 그대로"]),
    # already easy, low score
    ([h(1, 30, difficulty="쉬움", violated=("예산",))],
     ["예산 조건", "가격에 민감한 손님", "이미 가장 쉬운 난이도라 그대로", "힌트도 켰어요."]),
    # two rounds, last one low: the hint sentence names the last round
    ([h(1, 100), h(2, 40)], ["평균이 70점이라", "지난 판이 40점으로 50점에 못 미쳐서 힌트를 켰어요."]),
    # middle average, keep
    ([h(1, 60), h(2, 70, violated=("톤",), first="밝기", asked=("톤", "분위기", "예산"))],
     ["최근 2판 중 1판에서 톤 조건을 놓쳤어요.", "평균이 65점이라 난이도는 보통 그대로예요."]),
])
def test_reason_sentences(hist, words):
    d = coach_rule.decide(hist, 1, len(hist) + 1)
    for w in words:
        assert w in d["reason"], (w, d["reason"])
    assert ("힌트" in d["reason"]) == d["hint"]
