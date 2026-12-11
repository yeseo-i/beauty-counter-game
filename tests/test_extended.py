"""Extended experiment (SPEC 17): P, scenarios S1-S3, metrics, determinism, coach input."""
import json

import pytest

from backend.game.coach import COACH_VIEW_FIELDS
from backend.game.round import play_round
from backend.game.virtual_users import VIRTUAL_USERS
from experiments import extended, runner

TYPES = ["가격 민감형", "톤 확실형", "밝기 까다로움형", "분위기 중시형"]


def acted_as(rec, user):
    """Does this record equal what `user` does in the same round setting?

    Round 1 draws its customer type (11.4), so it is replayed with type None as the runner does.
    """
    ctype = None if rec["round"] == 1 else rec["settings"]["customer_type"]
    r = play_round(user, rec["seed"], rec["round"], ctype, rec["settings"]["difficulty"])
    return (r.questions, r.recommended_shade_id) == (rec["questions"], rec["recommended_shade_id"])


# --- P (17.3) -------------------------------------------------------------------

def test_p_asks_all_three_and_is_always_right():
    for ctype in TYPES:
        for difficulty in ["쉬움", "보통", "어려움"]:
            for seed in range(1, 21):
                r = play_round("P", seed, 1, ctype, difficulty)
                first = r.customer.first_words_condition
                assert sorted(r.grade.asked_conditions) == sorted(
                    c for c in ["톤", "밝기", "분위기", "예산"] if c != first)
                assert r.grade.is_correct and r.grade.score["total"] == 100


# --- scenarios (17.4) -----------------------------------------------------------

@pytest.mark.parametrize("method", ["rule_coach", "random"])
def test_s1_is_a_until_8_then_c(method):
    differs = 0
    for seed in (1, 2, 3):
        recs = extended.run_scenario(method, "S1", seed, "t")
        assert len(recs) == 20
        for rec in recs:
            expected = "A" if rec["round"] <= 8 else "C"
            assert acted_as(rec, expected), (seed, rec["round"])
            if rec["round"] >= 9 and not acted_as(rec, "A"):
                differs += 1
    assert differs > 0  # from round 9 the behaviour really is C, not A


@pytest.mark.parametrize("method", ["rule_coach", "random"])
def test_s2_becomes_p_after_third_budget_customer(method):
    fixed_runs = 0
    for seed in range(1, 6):
        recs = extended.run_scenario(method, "S2", seed, "t")
        met, fix = 0, None
        for rec in recs:  # count independently of extended.s2_fix_round
            if fix is None and met >= 3:
                fix = rec["round"]
            expected = "P" if fix is not None else "A"
            assert acted_as(rec, expected), (seed, rec["round"])
            met += rec["settings"]["customer_type"] == "가격 민감형"
        assert extended.s2_fix_round(recs) == (fix if fix is not None else
                                               (21 if met >= 3 else None))
        if fix is not None:
            fixed_runs += 1
            assert all(r["score"]["total"] == 100 for r in recs if r["round"] >= fix)
    assert fixed_runs > 0


def test_s2_counts_round_one():
    recs = [{"round": i, "settings": {"customer_type": t}}
            for i, t in enumerate(["가격 민감형", "톤 확실형", "가격 민감형", "가격 민감형", "톤 확실형"], 1)]
    assert extended.s2_fix_round(recs) == 5
    assert extended.s2_fix_round(recs[:3]) is None


@pytest.mark.parametrize("method", ["rule_coach", "random"])
def test_s3_starts_easy_and_is_b(method):
    for seed in (1, 4):
        recs = extended.run_scenario(method, "S3", seed, "t")
        first = recs[0]
        assert first["settings"] == {"customer_type": first["settings"]["customer_type"],
                                     "difficulty": "쉬움", "hint": False, "level_up": False}
        assert first["decision"]["decider"] == "start"
        assert first["decision"]["reason"] == "시작 설정"
        assert all(acted_as(rec, "B") for rec in recs)


def test_s3_round_one_type_same_as_standard_start():
    # 17.4: type drawn as in 11.4 (customer stream of round 1)
    recs = extended.run_scenario("rule_coach", "S3", 7, "t")
    assert recs[0]["settings"]["customer_type"] == play_round("B", 7, 1, None, "쉬움").customer.type


# --- metrics (17.5) on hand-made sessions --------------------------------------

def _session(targets, types, level_ups=None, difficulties=None, totals=None, violated=None):
    n = 20
    level_ups = level_ups or [False] * n
    difficulties = difficulties or ["보통"] * n
    totals = totals or [60] * n
    violated = violated or [[] for _ in range(n)]
    return [{"round": i + 1, "decision": {"target_weakness": targets[i]},
             "settings": {"customer_type": types[i], "difficulty": difficulties[i],
                          "level_up": level_ups[i]},
             "score": {"total": totals[i]}, "violated_conditions": violated[i]} for i in range(n)]


def test_s1_metrics():
    targets = ["none"] + ["budget"] * 10 + ["mood"] * 9   # round 12 is first mood -> k = 11
    types = ["톤 확실형"] * 9 + ["분위기 중시형"] * 5 + ["가격 민감형"] * 6  # rounds 10-14 mood, 15-20 budget
    m = extended.s1_metrics(_session(targets, types))
    assert m["a_rounds_to_mood"] == 3
    assert m["b_mood_share"] == pytest.approx(5 / 11)
    assert m["c_budget_share"] == pytest.approx(6 / 11)
    early = ["none"] + ["mood"] * 19  # mood before round 9 does not count; k=9 is the first that counts
    assert extended.s1_metrics(_session(early, types))["a_rounds_to_mood"] == 1
    assert extended.s1_metrics(_session(["none"] * 20, types))["a_rounds_to_mood"] is None


def test_s2_metrics():
    types = ["가격 민감형"] * 3 + ["톤 확실형"] * 5 + ["가격 민감형"] * 2 + ["톤 확실형"] * 10  # f = 4
    level_ups = [False] * 20
    level_ups[3] = True   # round 4 = f itself: does not count
    level_ups[6] = True   # round 7 -> 7 - 4 = 3
    totals = [40] * 3 + [100] * 17
    m = extended.s2_metrics(_session(["none"] * 20, types, level_ups=level_ups, totals=totals))
    assert m["fix_round"] == 4
    assert m["a_budget_after_fix"] == 2          # rounds 9, 10
    assert m["b_rounds_to_level_up"] == 3
    assert m["c_mean_score_after_fix"] == 100
    assert m["already_hard"] is False
    never = extended.s2_metrics(_session(["none"] * 20, ["톤 확실형"] * 20))
    assert never["fix_round"] is None


def test_s3_metrics():
    targets = ["none"] * 6 + ["brightness"] * 14          # round 7 -> k = 6
    difficulties = ["쉬움"] * 4 + ["보통"] * 4 + ["어려움"] * 12
    violated = [[] for _ in range(20)]
    for i in (8, 10, 15):
        violated[i] = ["밝기"]
    m = extended.s3_metrics(_session(targets, ["톤 확실형"] * 20, difficulties=difficulties,
                                     violated=violated))
    assert m == {"a_noticed_brightness": 6, "b_first_hard_round": 9, "c_brightness_violations": 3}


# --- determinism and coach input -----------------------------------------------

def test_same_seed_same_extended_result(tmp_path):
    a = extended.run_extended(["rule_coach", "random"], "d", seeds=(1, 2), runs_dir=tmp_path / "a")
    b = extended.run_extended(["rule_coach", "random"], "d", seeds=(1, 2), runs_dir=tmp_path / "b")
    assert a == b
    assert extended.compute(a) == extended.compute(b)
    assert (tmp_path / "a" / "d.jsonl").read_bytes() == (tmp_path / "b" / "d.jsonl").read_bytes()


LEAKS = ["S1", "S2", "S3", "scenario", "virtual_user", "player_id", "decision", "target_weakness",
         "budget", "brightness", "mood", "tone", "rule_coach", "random"]
LEAKS += [u.description for u in VIRTUAL_USERS.values()]
LEAKS += [s.title for s in extended.SCENARIOS.values()]


@pytest.mark.parametrize("method_name", ["rule_coach", "random"])
def test_coach_input_has_no_scenario_or_weakness(monkeypatch, method_name):
    seen = []
    real = runner.METHODS[method_name]

    def spy(*args, **kwargs):
        seen.append((args, kwargs))
        return real.decide(*args, **kwargs)

    monkeypatch.setitem(runner.METHODS, method_name,
                        runner.Method(spy, real.decider, real.fallback_to_rule))
    for sc in extended.SCENARIOS:
        extended.run_scenario(method_name, sc, 2, "leak")
    assert len(seen) == 3 * 19
    for args, kwargs in seen:
        assert kwargs == {}
        history, seed, next_round = args
        assert next_round == len(history) + 1
        assert all(set(item) == set(COACH_VIEW_FIELDS) for item in history)
        text = json.dumps(history, ensure_ascii=False)
        for leak in LEAKS:
            assert leak not in text, leak
