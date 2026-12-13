"""Web API (backend/app.py): one full round, question limits, nothing hidden before
the recommendation (SPEC 14.3), state kept across server restarts, score equals the
grader, and the record line has every SPEC 14.1 field.

Every test uses a temporary records folder; the real records/ is never touched.
"""
import itertools
import json

import pytest
from fastapi.testclient import TestClient

from backend.app import PLAYER_ID, QUESTIONS, create_app
from backend.game import coach_rule
from backend.game.coach import coach_view
from backend.game.customer import generate_customer
from backend.game.grading import CONDITION_QUESTIONS, Customer, grade
from backend.game.inventory import CONDITIONS, load_shades, shade_conditions
from backend.game.shelf import build_shelf

QUESTION_FOR = {cond: q for q, cond in CONDITION_QUESTIONS.items()}

# Keys that would carry hidden information (conditions, first-words condition,
# correct / wrong categories, grading output).
FORBIDDEN_KEYS = {"conditions", "first_words_condition", "correct_shade_ids", "correct_ids",
                  "categories", "category", "is_correct", "violated_conditions",
                  "mistake_conditions", "score", "customer", "seed", "fill_order",
                  # SPEC 14.3: the decision is disclosed only in the result.
                  "customer_type", "target_weakness", "reason", "decided_by", "decider",
                  "decision", "settings", "level_up", "next", "coach_memo"}
# SPEC 14.3: the only setting the browser gets while a round is open.
OPEN_ROUND_KEYS = {"round", "first_words", "hint", "questions", "max_questions", "asked",
                   "shelf", "difficulty", "hint_on"}


@pytest.fixture
def records_dir(tmp_path):
    return tmp_path / "records"


def seeds(start=1000):
    counter = itertools.count(start)
    return lambda: next(counter)


@pytest.fixture
def client(records_dir):
    return TestClient(create_app(records_dir=records_dir, coach_method="rule", new_seed=seeds()))


def hidden_customer(rnd, round_no):
    """Rebuild the hidden customer the same way the server does (test side only)."""
    with open(rnd["_records_dir"] / "state.json", encoding="utf-8") as f:
        cur = json.load(f)["current"]
    type_arg = None if cur["decision"]["decider"] == "start" else cur["settings"]["customer_type"]
    customer = generate_customer(cur["seed"], round_no, type_arg, cur["settings"]["difficulty"])
    shelf = build_shelf(cur["seed"], round_no, customer.type, customer.conditions,
                        cur["settings"]["difficulty"])
    return cur, customer, shelf


def new_round(client, records_dir):
    r = client.post("/api/round/new")
    assert r.status_code == 200, r.text
    body = r.json()
    body["_records_dir"] = records_dir
    return body


def all_keys(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k
            yield from all_keys(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from all_keys(v)


def assert_nothing_hidden(payload, customer, shelf):
    keys = set(all_keys(payload))
    assert not keys & FORBIDDEN_KEYS, keys & FORBIDDEN_KEYS
    text = json.dumps(payload, ensure_ascii=False)
    assert json.dumps(customer.conditions, ensure_ascii=False) not in text
    # Correct shades appear only as ordinary shelf cards, in the shuffled display order.
    if isinstance(payload, dict) and "shelf" in payload:
        assert [c["shade_id"] for c in payload["shelf"]] == list(shelf.shade_ids)
        for card in payload["shelf"]:
            assert set(card) == {"shade_id", "hex", "labels", "brand", "product_name", "shade_name"}


def play_full(client, records_dir, questions=None, pick="correct"):
    rnd = new_round(client, records_dir)
    cur, customer, shelf = hidden_customer(rnd, rnd["round"])
    if questions is None:
        questions = [QUESTION_FOR[c] for c in CONDITIONS if c != customer.first_words_condition]
    for q in questions:
        r = client.post(f"/api/round/{rnd['round']}/ask", json={"question": q})
        assert r.status_code == 200, r.text
    shade = shelf.correct_ids[0] if pick == "correct" else next(
        s for s in shelf.shade_ids if s not in shelf.correct_ids)
    r = client.post(f"/api/round/{rnd['round']}/recommend", json={"shade_id": shade})
    assert r.status_code == 200, r.text
    return rnd, customer, shelf, questions, shade, r.json()


# --- one full round --------------------------------------------------------------

def test_full_round_flow(client, records_dir):
    rnd = new_round(client, records_dir)
    assert rnd["round"] == 1
    assert rnd["first_words"]
    assert rnd["questions"] == QUESTIONS and len(QUESTIONS) == 7
    assert len(rnd["shelf"]) == 9
    assert set(rnd) - {"_records_dir"} == OPEN_ROUND_KEYS
    assert rnd["difficulty"] == "보통"
    assert rnd["hint_on"] is False and rnd["hint"] is None

    cur, customer, shelf = hidden_customer(rnd, 1)
    asked = [QUESTION_FOR[c] for c in CONDITIONS if c != customer.first_words_condition]
    for i, q in enumerate(asked):
        r = client.post("/api/round/1/ask", json={"question": q})
        assert r.status_code == 200
        assert r.json()["answer"]
        assert r.json()["questions_left"] == 2 - i

    r = client.post("/api/round/1/recommend", json={"shade_id": shelf.correct_ids[0]})
    assert r.status_code == 200
    res = r.json()
    assert res["is_correct"] is True
    assert res["score"] == {"recommendation": 60, "questions": 40, "total": 100}
    assert res["violated_conditions"] == []
    assert res["correct_shade_ids"] == shelf.correct_ids
    assert res["customer"]["conditions"] == customer.conditions
    # Coach memo = why this round (1) was set this way: the start setting.
    assert res["coach_memo"] == {
        "round": 1,
        "settings": {"customer_type": customer.type, "difficulty": "보통",
                     "hint": False, "level_up": False},
        "decision": {"decided_by": "start", "target_weakness": "none", "reason": "시작 설정"},
    }

    hist = client.get("/api/history").json()
    assert hist["current"] is None
    assert "next" not in hist
    assert [h["round"] for h in hist["finished"]] == [1]

    # Round 2 was decided at the recommendation and kept on the server; its memo comes
    # with round 2's result and matches what was stored.
    with open(records_dir / "state.json", encoding="utf-8") as f:
        stored2 = json.load(f)["next"]
    rnd2 = new_round(client, records_dir)
    assert rnd2["round"] == 2
    assert rnd2["difficulty"] == stored2["settings"]["difficulty"]
    assert rnd2["hint_on"] == stored2["settings"]["hint"]
    if rnd2["hint_on"]:
        assert rnd2["hint"] == f"이 손님은 {stored2['settings']['customer_type']} 같아요"
    _, _, shelf2 = hidden_customer(rnd2, 2)
    res2 = client.post("/api/round/2/recommend", json={"shade_id": shelf2.shade_ids[0]}).json()
    assert res2["coach_memo"]["settings"] == stored2["settings"]
    assert res2["coach_memo"]["decision"] == {"decided_by": "rule",
                                              "target_weakness": stored2["decision"]["target_weakness"],
                                              "reason": stored2["decision"]["reason"]}


def test_round_2_decision_is_the_rule_coach(client, records_dir):
    play_full(client, records_dir, questions=[], pick="wrong")  # low score -> hint next round
    rnd2 = new_round(client, records_dir)
    records = [json.loads(l) for l in open(records_dir / "plays.jsonl", encoding="utf-8")]
    with open(records_dir / "state.json", encoding="utf-8") as f:
        seed2 = json.load(f)["current"]["seed"]
    expected = coach_rule.decide(coach_view(records), seed2, 2)
    assert rnd2["difficulty"] == expected["difficulty"]
    assert rnd2["hint_on"] is True
    assert rnd2["hint"] == f"이 손님은 {expected['customer_type']} 같아요"
    _, _, shelf = hidden_customer(rnd2, 2)
    res = client.post("/api/round/2/recommend", json={"shade_id": shelf.shade_ids[0]}).json()
    assert res["coach_memo"]["settings"] == {k: expected[k] for k in
                                             ("customer_type", "difficulty", "hint", "level_up")}
    assert res["coach_memo"]["decision"] == {"decided_by": "rule",
                                             "target_weakness": expected["target_weakness"],
                                             "reason": expected["reason"]}


def test_new_round_refused_while_one_is_open(client, records_dir):
    new_round(client, records_dir)
    assert client.post("/api/round/new").status_code == 409


def test_wrong_round_id_is_refused(client, records_dir):
    rnd = new_round(client, records_dir)
    r = client.post(f"/api/round/{rnd['round'] + 1}/ask", json={"question": QUESTIONS[0]})
    assert r.status_code == 404


def test_recommend_shade_not_on_shelf_is_refused(client, records_dir):
    rnd = new_round(client, records_dir)
    off = next(s for s in load_shades() if s not in {c["shade_id"] for c in rnd["shelf"]})
    r = client.post("/api/round/1/recommend", json={"shade_id": off})
    assert r.status_code == 400
    assert not (records_dir / "plays.jsonl").exists()
    assert client.get("/api/history").json()["current"]["round"] == 1


# --- question limits ---------------------------------------------------------------

def test_question_not_in_list_is_refused(client, records_dir):
    new_round(client, records_dir)
    r = client.post("/api/round/1/ask", json={"question": "립스틱 좋아하세요?"})
    assert r.status_code == 400
    assert client.get("/api/history").json()["current"]["asked"] == []


def test_same_question_twice_is_refused(client, records_dir):
    new_round(client, records_dir)
    assert client.post("/api/round/1/ask", json={"question": QUESTIONS[4]}).status_code == 200
    r = client.post("/api/round/1/ask", json={"question": QUESTIONS[4]})
    assert r.status_code == 400
    assert len(client.get("/api/history").json()["current"]["asked"]) == 1


def test_fourth_question_is_refused(client, records_dir):
    new_round(client, records_dir)
    for q in QUESTIONS[:3]:
        assert client.post("/api/round/1/ask", json={"question": q}).status_code == 200
    r = client.post("/api/round/1/ask", json={"question": QUESTIONS[3]})
    assert r.status_code == 400
    assert len(client.get("/api/history").json()["current"]["asked"]) == 3


# --- nothing hidden before the recommendation --------------------------------------

def test_no_hidden_information_before_recommend(client, records_dir):
    # Several rounds, so that start, rule and hint rounds are all looked at.
    for _ in range(4):
        rnd = new_round(client, records_dir)
        cur, customer, shelf = hidden_customer(rnd, rnd["round"])
        payload = {k: v for k, v in rnd.items() if k != "_records_dir"}
        assert_nothing_hidden(payload, customer, shelf)
        for q in QUESTIONS[:3]:
            r = client.post(f"/api/round/{rnd['round']}/ask", json={"question": q})
            assert_nothing_hidden(r.json(), customer, shelf)
        bad = client.post(f"/api/round/{rnd['round']}/ask", json={"question": QUESTIONS[3]})
        assert_nothing_hidden(bad.json(), customer, shelf)
        hist = client.get("/api/history").json()
        assert_nothing_hidden(hist["current"], customer, shelf)
        assert "next" not in hist
        client.post(f"/api/round/{rnd['round']}/recommend", json={"shade_id": shelf.shade_ids[0]})


def decision_values(entry):
    """customer_type, target_weakness, reason of a stored state.json round entry."""
    return (entry["settings"]["customer_type"], entry["decision"]["target_weakness"],
            entry["decision"]["reason"])


def assert_decision_not_disclosed(payload, entry, allow_hint=False):
    """SPEC 14.3: none of the entry's customer_type / target_weakness / reason is in payload.

    With allow_hint, the hint sentence (hint rounds only) may name the customer type.
    """
    customer_type, target, reason = decision_values(entry)
    payload = dict(payload)
    if allow_hint and entry["settings"]["hint"]:
        assert payload["hint"] == f"이 손님은 {customer_type} 같아요"
        payload.pop("hint")
    else:
        assert payload.get("hint") is None
    keys = set(all_keys(payload))
    assert not keys & {"customer_type", "target_weakness", "reason", "decided_by", "decider",
                       "decision", "settings", "next", "coach_memo"}, keys
    text = json.dumps(payload, ensure_ascii=False)
    assert customer_type not in text
    assert reason not in text
    assert json.dumps(target) not in text  # a quoted value such as "budget"


def test_decisions_not_disclosed_before_recommend(client, records_dir):
    """This round's and the next round's customer_type / target_weakness / reason."""
    hint_rounds = 0
    for i in range(8):
        rnd = new_round(client, records_dir)
        no = rnd["round"]
        payload = {k: v for k, v in rnd.items() if k != "_records_dir"}
        assert set(payload) == OPEN_ROUND_KEYS
        with open(records_dir / "state.json", encoding="utf-8") as f:
            this = json.load(f)["current"]
        hint_rounds += this["settings"]["hint"]
        assert payload["hint_on"] == this["settings"]["hint"]
        assert payload["difficulty"] == this["settings"]["difficulty"]
        assert_decision_not_disclosed(payload, this, allow_hint=True)

        cur, customer, shelf = hidden_customer(rnd, no)
        # Alternate poor and good play so that hint rounds and rule decisions both occur.
        good = i % 2 == 1
        qs = [QUESTION_FOR[c] for c in CONDITIONS if c != customer.first_words_condition] if good else QUESTIONS[4:7]
        for q in qs:
            r = client.post(f"/api/round/{no}/ask", json={"question": q})
            assert r.status_code == 200
            assert_decision_not_disclosed(r.json(), this)
        refused = client.post(f"/api/round/{no}/ask", json={"question": qs[0]})
        assert refused.status_code == 400
        assert_decision_not_disclosed(refused.json(), this)

        hist = client.get("/api/history").json()
        assert "next" not in hist
        assert all(h["round"] < no for h in hist["finished"])
        assert_decision_not_disclosed(hist["current"], this, allow_hint=True)

        pick = shelf.correct_ids[0] if good else next(
            s for s in shelf.shade_ids if s not in shelf.correct_ids)
        res = client.post(f"/api/round/{no}/recommend", json={"shade_id": pick}).json()
        # The result discloses this round's decision ...
        assert res["coach_memo"]["settings"]["customer_type"] == this["settings"]["customer_type"]
        assert res["coach_memo"]["decision"]["reason"] == this["decision"]["reason"]
        # ... but not the next round's, which is now stored on the server.
        with open(records_dir / "state.json", encoding="utf-8") as f:
            nxt = json.load(f)["next"]
        assert nxt["round"] == no + 1
        # Everything in the result besides the memo of this round must not carry it.
        assert set(all_keys(res)) & {"next", "upcoming"} == set()
        # (coach_memo and customer are this round's and may name the same type by chance.)
        assert_decision_not_disclosed(
            {k: v for k, v in res.items() if k not in ("coach_memo", "customer")}, nxt)

        # Between rounds, history has finished rounds only; nothing about round no+1.
        hist = client.get("/api/history").json()
        assert hist["current"] is None and "next" not in hist
        assert [h["round"] for h in hist["finished"]] == list(range(1, no + 1))
        rest = {k: v for k, v in hist.items() if k != "finished"}
        assert_decision_not_disclosed(rest, nxt)
    assert hint_rounds >= 1, "no hint round happened; the hint exception was not tested"


# --- restart ---------------------------------------------------------------------------

def test_records_and_open_round_survive_restart(records_dir):
    c1 = TestClient(create_app(records_dir=records_dir, coach_method="rule", new_seed=seeds()))
    play_full(c1, records_dir)
    rnd = new_round(c1, records_dir)
    first_q = QUESTIONS[4]
    a1 = c1.post(f"/api/round/{rnd['round']}/ask", json={"question": first_q}).json()["answer"]
    before = c1.get("/api/history").json()

    # A new server process: new app object, same folder, different seed source.
    c2 = TestClient(create_app(records_dir=records_dir, coach_method="rule", new_seed=seeds(5000)))
    after = c2.get("/api/history").json()
    assert after == before
    assert after["current"]["round"] == 2
    assert after["current"]["asked"] == [{"question": first_q, "answer": a1}]
    assert [h["round"] for h in after["finished"]] == [1]

    # The open round continues: limits still count the question asked before the restart.
    assert c2.post("/api/round/2/ask", json={"question": first_q}).status_code == 400
    cur, customer, shelf = hidden_customer(rnd, 2)
    r = c2.post("/api/round/2/recommend", json={"shade_id": shelf.correct_ids[0]})
    assert r.status_code == 200
    assert [h["round"] for h in c2.get("/api/history").json()["finished"]] == [1, 2]


def test_answers_after_restart_match_an_uninterrupted_round(tmp_path):
    """Answers are drawn in question order; a restart in between must not change them."""
    qs = QUESTIONS[:3]
    a_dir, b_dir = tmp_path / "a", tmp_path / "b"
    ca = TestClient(create_app(records_dir=a_dir, coach_method="rule", new_seed=seeds()))
    ca.post("/api/round/new")
    straight = [ca.post("/api/round/1/ask", json={"question": q}).json()["answer"] for q in qs]

    cb = TestClient(create_app(records_dir=b_dir, coach_method="rule", new_seed=seeds()))
    cb.post("/api/round/new")
    split = []
    for q in qs:
        cb = TestClient(create_app(records_dir=b_dir, coach_method="rule", new_seed=seeds(9000)))
        split.append(cb.post("/api/round/1/ask", json={"question": q}).json()["answer"])
    assert split == straight


# --- score equals the grader, record has SPEC 14.1 fields --------------------------

@pytest.mark.parametrize("questions_pick", [("all", "correct"), ("none", "wrong"), ("mixed", "wrong")])
def test_score_matches_grader(client, records_dir, questions_pick):
    how, pick = questions_pick
    if how == "all":
        qs = None
    elif how == "none":
        qs = []
    else:
        qs = [QUESTIONS[0], QUESTIONS[5]]
    rnd, customer, shelf, asked, shade, res = play_full(client, records_dir, questions=qs, pick=pick)
    expected = grade(Customer(type=customer.type, conditions=customer.conditions,
                              first_words_condition=customer.first_words_condition),
                     list(shelf.shade_ids), asked, shade)
    assert res["score"] == expected.score
    assert res["violated_conditions"] == expected.violated_conditions
    assert res["is_correct"] == expected.is_correct
    assert res["asked_conditions"] == expected.asked_conditions
    rec = json.loads(open(records_dir / "plays.jsonl", encoding="utf-8").read().splitlines()[-1])
    assert rec["score"] == expected.score
    # The shade's labels decide the violated conditions (SPEC 8.1), as the grader says.
    labels = shade_conditions(load_shades()[shade])
    assert expected.violated_conditions == [c for c in CONDITIONS if labels[c] != customer.conditions[c]]


def test_record_line_has_every_spec_14_field(client, records_dir):
    play_full(client, records_dir)
    play_full(client, records_dir, questions=[], pick="wrong")
    lines = open(records_dir / "plays.jsonl", encoding="utf-8").read().splitlines()
    assert len(lines) == 2
    for line in lines:
        rec = json.loads(line)
        assert set(rec) == {"run_id", "method", "round", "player_id", "seed", "settings",
                            "decision", "customer", "shelf", "questions", "asked_conditions",
                            "recommended_shade_id", "is_correct", "violated_conditions", "score"}
        assert rec["run_id"] == "game"
        assert rec["method"] == "rule_coach"
        assert rec["player_id"] == PLAYER_ID
        assert isinstance(rec["seed"], int)
        assert set(rec["settings"]) == {"customer_type", "difficulty", "hint", "level_up"}
        assert set(rec["decision"]) == {"decider", "target_weakness", "reason",
                                        "type_matches_target", "ai_original", "invalid_reasons"}
        assert set(rec["customer"]) == {"conditions", "first_words_condition", "first_words"}
        assert set(rec["customer"]["conditions"]) == set(CONDITIONS)
        assert len(rec["shelf"]) == 9
        assert set(rec["score"]) == {"recommendation", "questions", "total"}
    r1, r2 = (json.loads(l) for l in lines)
    assert r1["decision"]["decider"] == "start" and r1["decision"]["type_matches_target"] is None
    assert r2["decision"]["decider"] == "rule"
    # Each round gets its own fresh seed.
    assert r1["seed"] != r2["seed"]


def test_default_seed_is_fresh_each_round(records_dir):
    c = TestClient(create_app(records_dir=records_dir, coach_method="rule"))
    play_full(c, records_dir)
    play_full(c, records_dir)
    recs = [json.loads(l) for l in open(records_dir / "plays.jsonl", encoding="utf-8")]
    assert all(isinstance(r["seed"], int) for r in recs)
    assert recs[0]["seed"] != recs[1]["seed"]


# --- coach method setting --------------------------------------------------------------

def test_coach_method_ai_is_not_ready_yet(records_dir):
    with pytest.raises(NotImplementedError):
        create_app(records_dir=records_dir, coach_method="ai")


def test_unknown_coach_method_is_refused(records_dir):
    with pytest.raises(ValueError):
        create_app(records_dir=records_dir, coach_method="magic")


def test_coach_method_from_environment(records_dir, monkeypatch):
    monkeypatch.setenv("COACH_METHOD", "ai")
    with pytest.raises(NotImplementedError):
        create_app(records_dir=records_dir)
    monkeypatch.setenv("COACH_METHOD", "rule")
    assert create_app(records_dir=records_dir).state.coach_method == "rule"
