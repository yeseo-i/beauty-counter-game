"""Screen presentation (SPEC 18): virtual sales, satisfaction stars, reaction lines,
the customer's picture and the end-of-day summary.

Checks that the picture says nothing about the customer type, that the numbers follow
SPEC 18, and that the day summary is computed from the records by code only (no coach,
no AI). No test touches records/, experiments/runs/ or a running server.
"""
import inspect
import json
from collections import Counter, defaultdict

import pytest
from fastapi.testclient import TestClient

from backend.app import QUESTIONS, create_app
from backend.game import presentation as pres
from backend.game.grading import CONDITION_QUESTIONS, UNRELATED_QUESTIONS
from backend.game.inventory import BUDGET, CONDITION_VALUES, CONDITIONS, load_shades
from backend.game.shelf import store_labels
from test_api import FORBIDDEN_KEYS, Player, all_keys, make_app

QUESTION_FOR = {cond: q for q, cond in CONDITION_QUESTIONS.items()}
TIER_UNITS = {"저가": 1, "중가": 2, "고가": 3}  # SPEC 18.2, written out again on purpose


@pytest.fixture(autouse=True)
def no_env(monkeypatch):
    monkeypatch.delenv("RECORDS_DIR", raising=False)
    monkeypatch.delenv("COACH_METHOD", raising=False)


# --- SPEC 18.3 stars (from the recommendation result) ----------------------------------

@pytest.mark.parametrize("violated,total,stars", [
    ([], 100, 3),                     # correct, every hidden condition asked
    ([], 90, 2), ([], 60, 2),         # correct, fewer question points
    (["밝기"], 60, 1),                # one wrong + 40 question points: still one star
    (["밝기"], 20, 1),
    (["톤", "예산"], 40, 0),          # two or more wrong: no star, whatever the questions
    (["톤", "밝기", "분위기", "예산"], 0, 0)])
def test_stars(violated, total, stars):
    assert pres.stars_for(violated, total) == stars


def test_wrong_lipstick_never_gets_two_stars():
    for total in range(0, 101, 10):
        assert pres.stars_for(["분위기"], total) <= 1
        assert pres.stars_for(["분위기", "톤"], total) == 0


@pytest.mark.parametrize("bad", [-1, 101, 50.0, True, None, "100"])
def test_stars_refuse_bad_totals(bad):
    with pytest.raises(ValueError):
        pres.stars_for([], bad)


# --- SPEC 18.2 virtual sales ----------------------------------------------------------

def test_sales_by_price_tier():
    seen = set()
    for sid, shade in load_shades().items():
        if shade["price_tier"] is None:  # never on a shelf (SPEC 6.1)
            continue
        tier = store_labels(sid)[BUDGET]
        if tier in seen:
            continue
        seen.add(tier)
        assert pres.sales_for(sid, True) == TIER_UNITS[tier]
        assert pres.sales_for(sid, False) == 0
    assert seen == set(TIER_UNITS)


def test_sales_unknown_shade():
    with pytest.raises(ValueError):
        pres.sales_for("no-such-shade", True)


# --- SPEC 18.1 days ---------------------------------------------------------------------

@pytest.mark.parametrize("round_no,expected", [
    (1, (1, 1)), (9, (1, 9)), (10, (1, 10)), (11, (2, 1)), (20, (2, 10)), (21, (3, 1)),
    (105, (11, 5))])
def test_day_of(round_no, expected):
    assert pres.day_of(round_no) == expected


@pytest.mark.parametrize("bad", [0, -3, 1.0, True])
def test_day_of_refuses_bad_round(bad):
    with pytest.raises(ValueError):
        pres.day_of(bad)


# --- SPEC 18.4 reactions ----------------------------------------------------------------

def test_reaction_lines_are_fixed_per_band():
    assert set(pres.REACTION_LINES) == {0, 1, 2, 3}
    for lines in pres.REACTION_LINES.values():
        assert 2 <= len(lines) <= 3
        assert len(set(lines)) == len(lines)


def test_reaction_follows_stars_and_seed():
    used = defaultdict(set)
    for seed in range(60):
        for stars in range(4):
            r = pres.reaction(seed, 3, stars)
            assert r["mood"] == pres.MOODS[stars]
            assert r["line"] in pres.REACTION_LINES[stars]
            assert pres.reaction(seed, 3, stars) == r  # same seed, same line
            used[stars].add(r["line"])
    with pytest.raises(ValueError):
        pres.reaction(1, 1, 4)
    for stars, lines in pres.REACTION_LINES.items():
        assert used[stars] == set(lines), "every line is reachable by some seed"


# --- SPEC 18.5 the customer's picture says nothing about the type ---------------------

def test_look_depends_on_seed_and_round_only():
    assert list(inspect.signature(pres.customer_look).parameters) == ["seed", "round_no"]
    look = pres.customer_look(5, 2)
    assert set(look) == set(pres.LOOK_PARTS)
    for part, value in look.items():
        assert value in pres.LOOK_PARTS[part]
    assert pres.customer_look(5, 2) == look


def _round2(seed, strategy):
    """Round 2 for a fixed seed after round 1 played with a given question strategy."""
    c = TestClient(make_app(new_seed=lambda: seed))
    p = Player(c)
    rnd = p.new()
    h = p.hidden(rnd)
    hidden = [cond for cond in CONDITIONS if cond != h.customer.first_words_condition]
    qs = [QUESTION_FOR[cond] for cond in hidden if cond != strategy]
    for q in qs:
        assert p.ask(rnd, q).status_code == 200
    assert p.recommend(rnd, h.shelf.correct_ids[0]).status_code == 200
    rnd2 = p.new()
    return p.hidden(rnd2).settings["customer_type"], rnd2["look"]


def test_same_seed_and_round_same_look_whatever_the_type():
    """The coach sends different customer types (the player skipped a different
    question in round 1); with the same seed the picture is the same."""
    seeds_with_several_types = 0
    for seed in range(1, 9):
        got = [_round2(seed, skipped) for skipped in CONDITIONS]
        types = {t for t, _ in got}
        looks = [json.dumps(look, sort_keys=True) for _, look in got]
        assert len(set(looks)) == 1, (seed, got)
        seeds_with_several_types += len(types) >= 2
    assert seeds_with_several_types >= 4, "types did not vary; the test proved nothing"


def test_look_does_not_single_out_a_type():
    """Round 1 over many seeds: every common picture part value (skin included) appears
    with every customer type and with every value of each hidden condition (warm and cool
    alike), so no part value points to a type or a condition."""
    c = TestClient(make_app(new_seed=iter(range(1, 801)).__next__))
    with_types = defaultdict(Counter)
    with_conds = defaultdict(lambda: defaultdict(Counter))
    for _ in range(800):
        rnd = c.post("/api/round/new", json={"player_id": "p", "history": []}).json()
        h = c.app.state.open_rounds[rnd["round_id"]]
        for part, value in rnd["look"].items():
            with_types[(part, value)][h.settings["customer_type"]] += 1
            for cond, cond_value in h.customer.conditions.items():
                with_conds[(part, value)][cond][cond_value] += 1
        c.app.state.open_rounds.clear()
    for (part, value), types in with_types.items():
        if sum(types.values()) >= 40:
            assert len(types) == 4, (part, value, dict(types))
            for cond, values in with_conds[(part, value)].items():
                assert len(values) == len(CONDITION_VALUES[cond]), (part, value, cond, dict(values))
    assert ("skin", "tint1") in with_types


def test_look_and_day_in_open_round_hide_nothing():
    c = TestClient(make_app())
    p = Player(c)
    rnd = p.new()
    h = p.hidden(rnd)
    for payload in (rnd["look"], rnd["day"]):
        assert not set(all_keys(payload)) & FORBIDDEN_KEYS
        text = json.dumps(payload, ensure_ascii=False)
        assert h.settings["customer_type"] not in text
        for value in h.customer.conditions.values():
            assert json.dumps(value, ensure_ascii=False) not in text
    assert rnd["day"] == {"day": 1, "customer_no": 1, "customers_per_day": 10}
    p.ask(rnd, QUESTIONS[0])
    again = c.get(f"/api/round/{rnd['round_id']}").json()
    assert again["look"] == rnd["look"] and again["day"] == rnd["day"]


# --- result stage -----------------------------------------------------------------------

def test_result_stage_matches_spec_18():
    c = TestClient(make_app())
    p = Player(c)
    for i in range(12):
        how = ["correct", "wrong", 3][i % 3]
        qs = None if i % 2 == 0 else QUESTIONS[4:6]
        rnd, h, _, _, shade, res = p.play(questions=qs, pick=how)
        st = res["stage"]
        total = res["score"]["total"]
        units = TIER_UNITS[store_labels(shade)[BUDGET]] if res["is_correct"] else 0
        assert st["sales_units"] == units
        # SPEC 18.3, written out again from the grading result
        wrong = len(res["violated_conditions"])
        want = (3 if total == 100 else 2) if wrong == 0 else 1 if wrong == 1 else 0
        assert st["stars"] == want and st["max_stars"] == 3
        assert st["reaction"] == pres.reaction(h.seed, h.round_no, want)
        assert (st["day"], st["customer_no"]) == pres.day_of(i + 1)
        assert st["closes_day"] is (i + 1 == 10)
        assert "stage" not in res["record"]  # the SPEC 14.1 record is unchanged


# --- SPEC 18.6 end-of-day summary -------------------------------------------------------

def play_rounds(n, coach_method="rule", **kw):
    c = TestClient(make_app(coach_method=coach_method, **kw))
    p = Player(c)
    for i in range(n):
        qs = [None, QUESTIONS[4:7], [QUESTIONS[0]], []][i % 4]
        p.play(questions=qs, pick=["correct", "wrong", 2][i % 3])
    return c, p


def expected_day(history, day):
    """SPEC 18 written out again from the records, independent of presentation.py."""
    rows = [r for r in history if (r["round"] - 1) // 10 + 1 == day]
    sales, stars, mistakes = 0, [], Counter()
    for r in rows:
        if r["is_correct"]:
            sales += TIER_UNITS[store_labels(r["recommended_shade_id"])[BUDGET]]
        t, wrong = r["score"]["total"], len(r["violated_conditions"])
        stars.append((3 if t == 100 else 2) if wrong == 0 else 1 if wrong == 1 else 0)
        first = r["customer"]["first_words_condition"]
        for cond in CONDITIONS:  # SPEC 9.2
            if cond in r["violated_conditions"] or (cond != first and cond not in r["asked_conditions"]):
                mistakes[cond] += 1
    return rows, sales, stars, mistakes


def test_day_summary_two_days():
    c, p = play_rounds(12)
    hist = json.loads(json.dumps(p.history, ensure_ascii=False))

    s1 = c.post("/api/day/summary", json={"history": hist, "day": 1}).json()
    rows, sales, stars, mistakes = expected_day(hist, 1)
    assert s1["day"] == 1 and s1["customers_done"] == 10 and s1["closed"] is True
    assert s1["sales_units"] == sales
    assert s1["stars_total"] == sum(stars)
    assert s1["satisfaction_avg"] == round(sum(stars) / 10, 2)
    assert s1["score_avg"] == round(sum(r["score"]["total"] for r in rows) / 10, 1)
    assert [r["total"] for r in s1["rounds"]] == [r["score"]["total"] for r in rows]
    assert [r["customer_no"] for r in s1["rounds"]] == list(range(1, 11))
    assert s1["correct_count"] == sum(r["is_correct"] for r in rows)
    want = sorted((m for m in CONDITIONS if mistakes[m]),
                  key=lambda m: (-mistakes[m], CONDITIONS.index(m)))
    assert s1["frequent_mistakes"] == [{"condition": m, "count": mistakes[m]} for m in want]
    for row, rec in zip(s1["rounds"], rows):
        assert row["customer_type"] == rec["settings"]["customer_type"]
        assert row["decided_by"] == rec["decision"]["decider"]
        assert row["reason"] == rec["decision"]["reason"]
        assert row["target_weakness"] == rec["decision"]["target_weakness"]
        assert row["fallback_reason"] is None
    assert s1["rounds"][0]["decided_by"] == "start"
    assert all(r["decided_by"] == "rule" for r in s1["rounds"][1:])

    # Default day: the day of the last finished round. Round numbers go on across days.
    s2 = c.post("/api/day/summary", json={"history": hist}).json()
    assert s2["day"] == 2 and s2["customers_done"] == 2 and s2["closed"] is False
    assert [r["round"] for r in s2["rounds"]] == [11, 12]
    assert [r["customer_no"] for r in s2["rounds"]] == [1, 2]
    assert s2["following_round"] == {"round": 13, "day": 2, "customer_no": 3}
    assert c.post("/api/day/summary", json={"history": hist, "day": 3}).status_code == 422


def test_day_summary_after_exactly_one_day_and_empty():
    c, p = play_rounds(10)
    s = c.post("/api/day/summary", json={"history": p.history}).json()
    assert s["day"] == 1 and s["closed"] is True
    assert s["following_round"] == {"round": 11, "day": 2, "customer_no": 1}
    s2 = c.post("/api/day/summary", json={"history": p.history, "day": 2}).json()
    assert s2["customers_done"] == 0 and s2["sales_units"] == 0
    assert s2["satisfaction_avg"] is None and s2["rounds"] == []
    empty = c.post("/api/day/summary", json={"history": []}).json()
    assert empty["day"] == 1 and empty["customers_done"] == 0
    assert empty["following_round"] == {"round": 1, "day": 1, "customer_no": 1}


def test_coach_continues_across_days():
    """Round 11 is decided from all ten earlier rounds, as without days (SPEC 18.1)."""
    c, p = play_rounds(10)
    rnd = p.new()
    assert rnd["round"] == 11 and rnd["day"] == {"day": 2, "customer_no": 1,
                                                  "customers_per_day": 10}


def test_day_summary_never_calls_a_coach(monkeypatch):
    class NoCalls:
        def decide(self, *a, **kw):
            raise AssertionError("the AI coach was called")

        def status(self):
            return {"ready": True, "note": "test"}

    c, p = play_rounds(3)
    ai_app = TestClient(create_app(coach_method="ai", ai_coach=NoCalls(), new_seed=lambda: 1))
    import backend.game.coach_rule as coach_rule
    monkeypatch.setattr(coach_rule, "decide", lambda *a, **kw: pytest.fail("rule coach called"))
    r = ai_app.post("/api/day/summary", json={"history": p.history})
    assert r.status_code == 200
    assert r.json()["customers_done"] == 3


def test_day_summary_shows_fallback_reason():
    c, p = play_rounds(2)
    hist = json.loads(json.dumps(p.history, ensure_ascii=False))
    hist[1]["decision"]["decider"] = "fallback"
    hist[1]["decision"]["ai_trace"] = {"fallback_reason": "AI 응답 시간 초과"}
    s = c.post("/api/day/summary", json={"history": hist}).json()
    assert s["rounds"][1]["decided_by"] == "fallback"
    assert s["rounds"][1]["fallback_reason"] == "AI 응답 시간 초과"


@pytest.mark.parametrize("change", ["order", "shade", "unshelvable", "total", "decider",
                                    "correct_but_violated"])
def test_day_summary_refuses_bad_history(change):
    c, p = play_rounds(2)
    hist = json.loads(json.dumps(p.history, ensure_ascii=False))
    if change == "order":
        hist = hist[::-1]
    elif change == "shade":
        hist[0]["recommended_shade_id"] = "no-such-shade"
    elif change == "unshelvable":
        hist[0]["recommended_shade_id"] = next(
            sid for sid, sh in load_shades().items() if sh["price_tier"] is None)
        hist[0]["is_correct"] = True
        hist[0]["violated_conditions"] = []  # consistent, so only the shade is wrong
    elif change == "total":
        hist[0]["score"]["total"] = 140
    elif change == "decider":
        hist[0]["decision"]["decider"] = "boss"
    else:
        hist[0]["is_correct"] = True
        hist[0]["violated_conditions"] = ["톤"]
    assert c.post("/api/day/summary", json={"history": hist}).status_code == 422


# --- SPEC 18.7 question feedback --------------------------------------------------------

def test_feedback_texts_and_particles():
    q = QUESTION_FOR
    items = pres.question_feedback(
        [q["톤"], q["예산"], QUESTIONS[4]], "톤", ["톤", "예산"], ["밝기", "분위기"])
    assert [(i["kind"], i["condition"], i["text"]) for i in items] == [
        ("repeat", "톤", "첫마디에서 이미 들은 조건이에요"),
        ("found", "예산", "손님 조건을 알아냈어요"),
        ("unrelated", None, "손님 조건과 상관없는 질문이었어요"),
        ("missed", "밝기", "밝기를 묻지 않았어요"),
        ("missed", "분위기", "분위기를 묻지 않았어요"),
    ]
    assert [i["question"] for i in items[:3]] == [q["톤"], q["예산"], QUESTIONS[4]]
    assert pres.missed_text("톤") == "톤을 묻지 않았어요"
    assert pres.missed_text("예산") == "예산을 묻지 않았어요"


def test_feedback_violated_but_asked_is_not_missed():
    """A condition asked and then violated is a mistake (SPEC 9.2) but was not 'not asked'."""
    q = QUESTION_FOR
    items = pres.question_feedback([q["밝기"]], "톤", ["밝기"], ["밝기", "분위기", "예산"])
    assert [(i["kind"], i["condition"]) for i in items] == [
        ("found", "밝기"), ("missed", "분위기"), ("missed", "예산")]


def test_feedback_refuses_mismatched_grading():
    with pytest.raises(ValueError):
        pres.question_feedback([QUESTION_FOR["톤"]], "밝기", [], [])
    with pytest.raises(ValueError):
        pres.question_feedback([], "밝기", ["톤"], [])


@pytest.mark.parametrize("qs", [None, [], QUESTIONS[4:7], [QUESTIONS[0], QUESTIONS[5]],
                                QUESTIONS[0:3], [QUESTIONS[3], QUESTIONS[1], QUESTIONS[6]]])
def test_feedback_in_result_matches_grading(qs):
    c = TestClient(make_app())
    p = Player(c)
    for pick in ("correct", "wrong"):
        rnd, h, asked, _, _, res = p.play(questions=qs, pick=pick)
        fb = res["question_feedback"]
        first = h.customer.first_words_condition
        # One line per question, in order, judged from the question list alone.
        assert [i["question"] for i in fb[:len(asked)]] == asked
        for item, question in zip(fb, asked):
            cond = CONDITION_QUESTIONS.get(question)
            want = "unrelated" if cond is None else "repeat" if cond == first else "found"
            assert (item["kind"], item["condition"]) == (want, cond)
        # Then every hidden condition that was not asked, in SPEC 2.1 order.
        asked_conds = {CONDITION_QUESTIONS[x] for x in asked if x in CONDITION_QUESTIONS}
        missed = [c2 for c2 in CONDITIONS if c2 != first and c2 not in asked_conds]
        assert [(i["kind"], i["condition"]) for i in fb[len(asked):]] == [("missed", m) for m in missed]
        assert set(missed) <= set(res["mistake_conditions"])
        assert "question_feedback" not in res["record"]  # the SPEC 14.1 record is unchanged


# --- SPEC 18.8 day-based saving and restarting -------------------------------------------

def plan(c, scope, history):
    r = c.post("/api/restart/plan", json={"scope": scope, "history": history})
    assert r.status_code == 200, r.text
    return r.json()


def keep(history, plan_result):
    """What the browser does with the plan: keep the listed rounds, unchanged."""
    return [r for r in history if r["round"] in plan_result["kept_rounds"]]


def test_restart_today_keeps_earlier_days_and_the_coach_sees_only_them(monkeypatch):
    c, p = play_rounds(23)
    full = json.loads(json.dumps(p.history, ensure_ascii=False))  # localStorage copy
    rnd = p.new()  # round 24 is open when the player restarts the day
    pl = plan(c, "day", full)
    assert pl["kept_rounds"] == list(range(1, 21))
    assert pl["removed_rounds"] == [21, 22, 23]
    assert pl["confirmed_days"] == 2 and pl["restart_day"] == 3
    assert pl["following_round"] == {"round": 21, "day": 3, "customer_no": 1}
    assert c.get(f"/api/round/{rnd['round_id']}").status_code == 200  # the plan changes nothing

    kept = keep(full, pl)
    assert kept == full[:20]  # days 1 and 2, every field unchanged

    # The browser drops its open round, then starts again from customer 1 of day 3.
    assert c.delete(f"/api/round/{rnd['round_id']}").status_code == 204
    assert c.get(f"/api/round/{rnd['round_id']}").status_code == 404

    from backend.game import coach_rule
    from backend.game.coach import coach_view
    seen = []
    real = coach_rule.decide

    def spy(view, seed, round_no):
        seen.append([r["round"] for r in view])
        return real(view, seed, round_no)

    monkeypatch.setattr(coach_rule, "decide", spy)
    seed = 4242
    c2 = TestClient(make_app(new_seed=lambda: seed))
    new = c2.post("/api/round/new", json={"player_id": "p1", "history": kept}).json()
    assert new["round"] == 21
    assert new["day"] == {"day": 3, "customer_no": 1, "customers_per_day": 10}
    # What reached the coach: rounds 1-20 only; the removed rounds 21-23 are gone.
    assert seen == [list(range(1, 21))]
    h = c2.app.state.open_rounds[new["round_id"]]
    direct = real(coach_view(kept), seed, 21)
    assert h.decision["reason"] == direct["reason"]
    assert h.settings == {k: direct[k] for k in ("customer_type", "difficulty", "hint", "level_up")}


def test_restart_today_right_after_closing_removes_nothing():
    c, p = play_rounds(20)
    pl = plan(c, "day", p.history)
    assert pl["removed_rounds"] == [] and pl["kept_rounds"] == list(range(1, 21))
    assert pl["following_round"] == {"round": 21, "day": 3, "customer_no": 1}


def test_restart_today_on_day_one():
    c, p = play_rounds(4)
    pl = plan(c, "day", p.history)
    assert pl["kept_rounds"] == [] and pl["removed_rounds"] == [1, 2, 3, 4]
    assert pl["confirmed_days"] == 0 and pl["following_round"]["round"] == 1


def test_restart_all_empties_the_records():
    c, p = play_rounds(13)
    pl = plan(c, "all", p.history)
    assert pl["kept_rounds"] == [] and pl["removed_rounds"] == list(range(1, 14))
    assert keep(p.history, pl) == []
    assert pl["following_round"] == {"round": 1, "day": 1, "customer_no": 1}
    new = c.post("/api/round/new", json={"player_id": "p1", "history": []}).json()
    assert new["round"] == 1
    assert c.app.state.open_rounds[new["round_id"]].decision["decider"] == "start"


def test_restart_refuses_bad_input():
    c, p = play_rounds(2)
    assert c.post("/api/restart/plan", json={"scope": "week", "history": p.history}).status_code == 422
    assert c.post("/api/restart/plan", json={"scope": "day", "history": p.history[::-1]}).status_code == 422
    assert c.delete("/api/round/no-such-round").status_code == 404


def test_feedback_topic_and_value():
    """SPEC 18.7 (v1.14): what each line found out. Display only; kinds are unchanged."""
    q = QUESTION_FOR
    conds = {"톤": "웜", "밝기": "밝음", "분위기": "차분", "예산": "중가"}
    items = pres.question_feedback([q["톤"], q["예산"], QUESTIONS[4]], "톤", ["톤", "예산"],
                                   ["밝기", "분위기"], conds)
    assert [(i["kind"], i["topic"], i["value"]) for i in items] == [
        ("repeat", "톤", "웜"),
        ("found", "예산", "중가"),
        ("unrelated", pres.UNRELATED_TOPICS[QUESTIONS[4]], None),
        ("missed", "밝기", None),
        ("missed", "분위기", None),
    ]
    assert set(pres.UNRELATED_TOPICS) == set(UNRELATED_QUESTIONS)
    assert all(t.endswith("질문") for t in pres.UNRELATED_TOPICS.values())


def test_feedback_value_in_result_is_customer_value():
    c = TestClient(make_app())
    p = Player(c)
    _, h, asked, _, _, res = p.play(questions=QUESTIONS[0:3], pick="correct")
    for item in res["question_feedback"]:
        if item["kind"] in ("found", "repeat"):
            assert item["value"] == res["customer"]["conditions"][item["condition"]]
        else:
            assert item["value"] is None
