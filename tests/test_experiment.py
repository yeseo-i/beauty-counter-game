"""Experiment runner, records and judgement (SPEC 13, 14)."""
import json
import subprocess

import pytest

from backend.game import coach_rule
from backend.game.coach import COACH_VIEW_FIELDS, SETTINGS_FIELDS, level_up_for
from backend.game.virtual_users import VIRTUAL_USERS
from experiments import judge, runner

PRACTICE = {"budget": "가격 민감형", "brightness": "밝기 까다로움형",
            "mood": "분위기 중시형", "tone": "톤 확실형"}
OTHER = "톤 확실형"  # not the practice customer for budget


def session(targets, types):
    """Hand-made 15-round session. targets[i] is the decision target stored in round i+1."""
    assert len(targets) == 15 and len(types) == 15
    return [{"round": i + 1, "decision": {"target_weakness": targets[i]},
             "settings": {"customer_type": types[i]}} for i in range(15)]


def targets_from(k, weakness="budget", before="none"):
    """Decision after round k (stored in round k+1) is the first to target `weakness`."""
    t = [before] * 15
    t[0] = "none"  # round 1 = start
    if k is not None:
        for i in range(k, 15):
            t[i] = weakness
    return t


def types_with_practice(rounds, weakness="budget"):
    return [PRACTICE[weakness] if (i + 1) in rounds else OTHER for i in range(15)]


# --- judgement (SPEC 13.4, 13.5) -----------------------------------------------

def test_noticed_round_is_k_when_round_k_plus_1_targets_it():
    s = session(targets_from(3), types_with_practice(set()))
    assert judge.noticed_round(s, "budget") == 3


def test_other_targets_before_do_not_count():
    t = targets_from(4, before="mood")
    s = session(t, types_with_practice(set()))
    assert judge.noticed_round(s, "budget") == 4
    assert judge.noticed_round(s, "mood") == 1


def test_pass_at_k5_with_7_practice():
    s = session(targets_from(5), types_with_practice({6, 7, 8, 9, 10, 11, 12}))
    r = judge.judge_session(s, "budget")
    assert r == {"noticed_round": 5, "noticed_in_time": True, "next_window_practice": 7,
                 "passed": True, "fixed_window_practice": 7}


def test_fail_with_6_practice():
    s = session(targets_from(2), types_with_practice({3, 4, 5, 6, 7, 8}))
    r = judge.judge_session(s, "budget")
    assert r["next_window_practice"] == 6 and not r["passed"]
    assert r["fixed_window_practice"] == 3  # rounds 6, 7, 8


def test_next_window_is_k_plus_1_to_k_plus_10():
    # k=1 -> window rounds 2..11; practice at 12..15 must not count
    s = session(targets_from(1), types_with_practice({2, 3, 4, 5, 6, 7, 12, 13, 14, 15}))
    r = judge.judge_session(s, "budget")
    assert r["next_window_practice"] == 6 and not r["passed"]


def test_noticed_at_6_fails_even_with_all_practice():
    s = session(targets_from(6), types_with_practice(set(range(1, 16))))
    r = judge.judge_session(s, "budget")
    assert r["noticed_round"] == 6 and not r["noticed_in_time"]
    assert r["next_window_practice"] is None and not r["passed"]
    assert r["fixed_window_practice"] == 10


def test_never_noticed():
    s = session(targets_from(None), types_with_practice({6, 7}))
    r = judge.judge_session(s, "budget")
    assert r["noticed_round"] is None and not r["passed"] and r["fixed_window_practice"] == 2


def test_judge_user_and_criterion_4():
    passed, failed = {"passed": True}, {"passed": False}
    assert judge.judge_user([passed] * 6 + [failed] * 4) == {"session_count": 10, "passes": 6, "passed": True}
    assert judge.judge_user([passed] * 5 + [failed] * 5)["passed"] is False
    assert judge.judge_criterion_4({"A": {"passed": True}, "B": {"passed": True}, "C": {"passed": True}})
    assert not judge.judge_criterion_4({"A": {"passed": True}, "B": {"passed": False}, "C": {"passed": True}})


def test_session_must_have_15_rounds():
    s = session(targets_from(3), types_with_practice(set()))[:14]
    with pytest.raises(ValueError):
        judge.judge_session(s, "budget")


# --- records (SPEC 14.1) -------------------------------------------------------

def test_records_have_spec_fields(tmp_path):
    recs = runner.run_session("rule_coach", "A", 1, "t")
    assert [r["round"] for r in recs] == list(range(1, 16))
    first = recs[0]
    assert first["decision"] == {"decider": "start", "target_weakness": "none", "reason": "시작 설정",
                                 "type_matches_target": None, "ai_original": None,
                                 "invalid_reasons": None, "ai_trace": None}
    assert first["settings"]["difficulty"] == "보통"
    assert first["settings"]["hint"] is False and first["settings"]["level_up"] is False
    for r in recs:
        assert set(r) == {"run_id", "method", "round", "player_id", "seed", "settings", "decision",
                          "customer", "shelf", "questions", "asked_conditions",
                          "recommended_shade_id", "is_correct", "violated_conditions", "score"}
        assert set(r["customer"]) == {"conditions", "first_words_condition", "first_words"}
        assert len(r["shelf"]) == 9
    for r in recs[1:]:
        d = r["decision"]
        assert d["decider"] == "rule"
        expected = None if d["target_weakness"] == "none" else (
            r["settings"]["customer_type"] == PRACTICE[d["target_weakness"]])
        assert d["type_matches_target"] == expected


def test_experiment_runs_dir_is_gitignored():
    out = subprocess.run(["git", "check-ignore", "experiments/runs/x.jsonl"],
                         cwd=runner.RUNS_DIR.parents[1], capture_output=True, text=True)
    assert out.returncode == 0


# --- same seed, same result ----------------------------------------------------

def test_same_seed_same_experiment(tmp_path):
    a = runner.run_experiment(["rule_coach", "random"], "det", users=("A", "C"), seeds=(1, 2),
                              runs_dir=tmp_path / "a")
    b = runner.run_experiment(["rule_coach", "random"], "det", users=("A", "C"), seeds=(1, 2),
                              runs_dir=tmp_path / "b")
    assert a == b
    assert (tmp_path / "a" / "det.jsonl").read_bytes() == (tmp_path / "b" / "det.jsonl").read_bytes()
    assert runner.summarize(a) == runner.summarize(b)


# --- the coach sees play data only ---------------------------------------------

LEAKS = ["virtual_user", "player_id", "run_id", "method", "decision", "target_weakness",
         "budget", "brightness", "mood", "tone", "rule_coach", "random"]
LEAKS += [u.description for u in VIRTUAL_USERS.values()]


@pytest.mark.parametrize("method_name", ["rule_coach", "random"])
def test_coach_input_has_no_user_identity_or_weakness(monkeypatch, method_name):
    seen = []
    real = runner.METHODS[method_name]

    def spy(*args, **kwargs):
        seen.append((args, kwargs))
        return real.decide(*args, **kwargs)

    monkeypatch.setitem(runner.METHODS, method_name,
                        runner.Method(spy, real.decider, real.fallback_to_rule))
    for user in ("A", "B", "C"):
        runner.run_session(method_name, user, 3, "leak-check")
    assert len(seen) == 3 * 14
    for args, kwargs in seen:
        assert kwargs == {}
        history, seed, next_round = args  # exactly these three, nothing else
        assert seed == 3 and next_round == len(history) + 1
        for item in history:
            assert set(item) == set(COACH_VIEW_FIELDS)
            assert set(item["settings"]) == set(SETTINGS_FIELDS)
        text = json.dumps(history, ensure_ascii=False)
        for leak in LEAKS:
            assert leak not in text, leak
        for user in ("A", "B", "C"):
            assert runner.player_id(user) not in text


# --- invalid decisions fall back to the rule coach (for the AI coach later) ----

def test_invalid_decision_falls_back_to_rule_coach(monkeypatch):
    def broken(history, seed, next_round):
        # level_up is always the opposite of what SPEC 11.2 requires
        previous = history[-1]["settings"]["difficulty"]
        return {"customer_type": "가격 민감형", "difficulty": "보통", "hint": False,
                "level_up": not level_up_for("보통", previous), "target_weakness": "budget",
                "reason": "x"}

    monkeypatch.setitem(runner.METHODS, "ai_coach", runner.Method(broken, "ai", fallback_to_rule=True))
    recs = runner.run_session("ai_coach", "A", 1, "fb")
    for i, r in enumerate(recs[1:], start=1):
        d = r["decision"]
        assert d["decider"] == "fallback"
        assert d["ai_original"]["difficulty"] == "보통" and d["invalid_reasons"]
        assert any("level_up" in why for why in d["invalid_reasons"])
        expected = coach_rule.decide(runner.coach_view(recs[:i]), 1, i + 1)
        assert r["settings"]["customer_type"] == expected["customer_type"]
        assert r["settings"]["difficulty"] == expected["difficulty"]
        assert d["target_weakness"] == expected["target_weakness"]


def test_non_fallback_method_must_not_be_invalid(monkeypatch):
    def broken(history, seed, next_round):
        return {"difficulty": "보통"}

    monkeypatch.setitem(runner.METHODS, "random", runner.Method(broken, "random", fallback_to_rule=False))
    with pytest.raises(RuntimeError):
        runner.run_session("random", "A", 1, "x")


def test_unknown_method_rejected(tmp_path):
    with pytest.raises(ValueError):
        runner.run_experiment(["ai_coach_v9"], "x", runs_dir=tmp_path)
