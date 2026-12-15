"""Web API (backend/app.py), SPEC v1.6 storage:

- finished rounds live in the browser and come back with each new-round request,
- the open round lives in server memory under a random id,
- records/ is never read; RECORDS_DIR only gets an appended copy.

Covers: one full round, question limits, nothing hidden before the recommendation
(SPEC 14.3), the rule coach deciding from browser history exactly as in the
experiments, two or more players at once, unknown round ids after a restart,
score equals the grader, and the record line has every SPEC 14.1 field.

No test touches the real records/ folder or a running server.
"""
import itertools
import json
import threading

import pytest
from fastapi.testclient import TestClient

import backend.app as app_mod
from backend.app import QUESTIONS, ROUND_NOT_FOUND, create_app
from backend.game import coach_ai, coach_rule
from backend.game.coach import coach_view
from backend.game.grading import CONDITION_QUESTIONS, grade
from backend.game.inventory import CONDITIONS, load_shades, shade_conditions
from experiments import runner

QUESTION_FOR = {cond: q for q, cond in CONDITION_QUESTIONS.items()}

# Keys that would carry hidden information before the recommendation.
FORBIDDEN_KEYS = {"conditions", "first_words_condition", "correct_shade_ids", "correct_ids",
                  "categories", "category", "is_correct", "violated_conditions",
                  "mistake_conditions", "score", "customer", "seed", "fill_order", "record",
                  # SPEC 14.3: the decision is disclosed only in the result.
                  "customer_type", "target_weakness", "reason", "decided_by", "decider",
                  "decision", "settings", "level_up", "next", "coach_memo"}
# SPEC 14.3: everything the browser gets while a round is open.
OPEN_ROUND_KEYS = {"round_id", "round", "first_words", "hint", "questions", "max_questions",
                   "asked", "shelf", "difficulty", "hint_on",
                   # SPEC 18 presentation: day position and the customer's picture
                   # (tests/test_presentation.py checks the picture says nothing of the type).
                   "day", "look"}
SETTINGS_KEYS = ("customer_type", "difficulty", "hint", "level_up")
SPEC_14_FIELDS = {"run_id", "method", "round", "player_id", "seed", "settings", "decision",
                  "customer", "shelf", "questions", "asked_conditions", "recommended_shade_id",
                  "is_correct", "violated_conditions", "score"}


@pytest.fixture(autouse=True)
def no_records_env(monkeypatch):
    monkeypatch.delenv("RECORDS_DIR", raising=False)
    monkeypatch.delenv("COACH_METHOD", raising=False)


def seeds(start=1000):
    counter = itertools.count(start)
    return lambda: next(counter)


def make_app(**kw):
    kw.setdefault("coach_method", "rule")
    kw.setdefault("new_seed", seeds())
    return create_app(**kw)


class Player:
    """A browser: keeps its finished rounds (like localStorage) and sends them back."""

    def __init__(self, client, player_id="p1"):
        self.client = client
        self.player_id = player_id
        self.history = []

    def new(self):
        r = self.client.post("/api/round/new",
                             json={"player_id": self.player_id, "history": self.history})
        assert r.status_code == 200, r.text
        return r.json()

    def hidden(self, rnd):
        """Server-side round (test only): customer, shelf, settings, decision."""
        return self.client.app.state.open_rounds[rnd["round_id"]]

    def ask(self, rnd, question):
        return self.client.post(f"/api/round/{rnd['round_id']}/ask", json={"question": question})

    def recommend(self, rnd, shade_id):
        r = self.client.post(f"/api/round/{rnd['round_id']}/recommend", json={"shade_id": shade_id})
        if r.status_code == 200:
            # JSON round trip, as localStorage would do.
            self.history.append(json.loads(json.dumps(r.json()["record"], ensure_ascii=False)))
        return r

    def play(self, questions=None, pick="correct"):
        rnd = self.new()
        h = self.hidden(rnd)
        if questions is None:
            questions = [QUESTION_FOR[c] for c in CONDITIONS if c != h.customer.first_words_condition]
        answers = []
        for q in questions:
            r = self.ask(rnd, q)
            assert r.status_code == 200, r.text
            answers.append(r.json()["answer"])
        if pick == "correct":
            shade = h.shelf.correct_ids[0]
        elif pick == "wrong":
            shade = next(s for s in h.shelf.shade_ids if s not in h.shelf.correct_ids)
        else:
            shade = h.shelf.shade_ids[pick]
        res = self.recommend(rnd, shade)
        assert res.status_code == 200, res.text
        return rnd, h, questions, answers, shade, res.json()


@pytest.fixture
def client():
    return TestClient(make_app())


@pytest.fixture
def player(client):
    return Player(client)


def all_keys(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k
            yield from all_keys(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from all_keys(v)


def assert_nothing_hidden(payload, h):
    keys = set(all_keys(payload))
    assert not keys & FORBIDDEN_KEYS, keys & FORBIDDEN_KEYS
    text = json.dumps(payload, ensure_ascii=False)
    assert json.dumps(h.customer.conditions, ensure_ascii=False) not in text
    if isinstance(payload, dict) and "shelf" in payload:
        # Correct shades appear only as ordinary cards, in the shuffled display order.
        assert [c["shade_id"] for c in payload["shelf"]] == list(h.shelf.shade_ids)
        for card in payload["shelf"]:
            assert set(card) == {"shade_id", "hex", "labels", "brand", "product_name", "shade_name"}


def assert_decision_not_disclosed(payload, h, allow_hint=False):
    """SPEC 14.3: no customer_type / target_weakness / reason of this round.

    With allow_hint, the hint sentence (hint rounds only) may name the customer type.
    """
    customer_type = h.settings["customer_type"]
    payload = dict(payload)
    if allow_hint and h.settings["hint"]:
        assert payload["hint"] == f"이 손님은 {customer_type} 같아요"
        payload.pop("hint")
    else:
        assert payload.get("hint") is None
    keys = set(all_keys(payload))
    assert not keys & {"customer_type", "target_weakness", "reason", "decided_by", "decider",
                       "decision", "settings", "next", "coach_memo"}, keys
    text = json.dumps(payload, ensure_ascii=False)
    assert customer_type not in text
    assert h.decision["reason"] not in text
    assert json.dumps(h.decision["target_weakness"]) not in text  # quoted, e.g. "budget"


# --- one full round --------------------------------------------------------------

def test_full_round_flow(client, player):
    assert client.get("/api/config").json() == {"coach_method": "rule"}
    rnd = player.new()
    assert set(rnd) == OPEN_ROUND_KEYS
    assert rnd["round"] == 1
    assert rnd["first_words"]
    assert rnd["questions"] == QUESTIONS and len(QUESTIONS) == 7
    assert len(rnd["shelf"]) == 9
    assert rnd["difficulty"] == "보통"
    assert rnd["hint_on"] is False and rnd["hint"] is None
    assert client.get(f"/api/round/{rnd['round_id']}").json() == rnd

    h = player.hidden(rnd)
    asked = [QUESTION_FOR[c] for c in CONDITIONS if c != h.customer.first_words_condition]
    for i, q in enumerate(asked):
        r = player.ask(rnd, q)
        assert r.status_code == 200
        assert r.json()["answer"]
        assert r.json()["questions_left"] == 2 - i
    reloaded = client.get(f"/api/round/{rnd['round_id']}").json()  # e.g. after a page reload
    assert [a["question"] for a in reloaded["asked"]] == asked

    r = player.recommend(rnd, h.shelf.correct_ids[0])
    assert r.status_code == 200
    res = r.json()
    assert res["is_correct"] is True
    assert res["score"] == {"recommendation": 60, "questions": 40, "total": 100}
    assert res["violated_conditions"] == []
    assert res["correct_shade_ids"] == h.shelf.correct_ids
    assert res["customer"]["conditions"] == h.customer.conditions
    assert res["coach_memo"] == {
        "round": 1,
        "settings": {"customer_type": h.customer.type, "difficulty": "보통",
                     "hint": False, "level_up": False},
        "decision": {"decided_by": "start", "target_weakness": "none", "reason": "시작 설정",
                     "fallback_reason": None},
    }
    assert set(res["record"]) == SPEC_14_FIELDS
    assert res["record"]["player_id"] == "p1"

    # The finished round is gone from the server; the browser has it.
    assert client.get(f"/api/round/{rnd['round_id']}").status_code == 404
    assert player.recommend(rnd, h.shelf.correct_ids[0]).status_code == 404
    assert len(player.history) == 1

    rnd2 = player.new()
    assert rnd2["round"] == 2
    assert rnd2["round_id"] != rnd["round_id"]


def test_new_round_while_one_is_open_starts_another(client, player):
    """No per-player state on the server: a second new round simply gets its own id."""
    a, b = player.new(), player.new()
    assert a["round_id"] != b["round_id"]
    assert a["round"] == b["round"] == 1
    assert client.get(f"/api/round/{a['round_id']}").status_code == 200


def test_recommend_shade_not_on_shelf_is_refused(client, player):
    rnd = player.new()
    off = next(s for s in load_shades() if s not in {c["shade_id"] for c in rnd["shelf"]})
    assert player.recommend(rnd, off).status_code == 400
    assert client.get(f"/api/round/{rnd['round_id']}").status_code == 200  # still open
    assert player.history == []


# --- question limits ---------------------------------------------------------------

def test_question_not_in_list_is_refused(client, player):
    rnd = player.new()
    assert player.ask(rnd, "립스틱 좋아하세요?").status_code == 400
    assert client.get(f"/api/round/{rnd['round_id']}").json()["asked"] == []


def test_same_question_twice_is_refused(client, player):
    rnd = player.new()
    assert player.ask(rnd, QUESTIONS[4]).status_code == 200
    assert player.ask(rnd, QUESTIONS[4]).status_code == 400
    assert len(client.get(f"/api/round/{rnd['round_id']}").json()["asked"]) == 1


def test_fourth_question_is_refused(client, player):
    rnd = player.new()
    for q in QUESTIONS[:3]:
        assert player.ask(rnd, q).status_code == 200
    assert player.ask(rnd, QUESTIONS[3]).status_code == 400
    assert len(client.get(f"/api/round/{rnd['round_id']}").json()["asked"]) == 3


# --- nothing hidden before the recommendation --------------------------------------

def test_no_hidden_information_before_recommend(client, player):
    for _ in range(4):
        rnd = player.new()
        h = player.hidden(rnd)
        assert_nothing_hidden(rnd, h)
        for q in QUESTIONS[:3]:
            assert_nothing_hidden(player.ask(rnd, q).json(), h)
        assert_nothing_hidden(player.ask(rnd, QUESTIONS[3]).json(), h)
        assert_nothing_hidden(client.get(f"/api/round/{rnd['round_id']}").json(), h)
        player.recommend(rnd, h.shelf.shade_ids[0])


def test_decisions_not_disclosed_before_recommend(client, player):
    """This round's customer_type / target_weakness / reason; the hint sentence is the
    only exception. The next round's decision is made only at its new-round request
    (SPEC 14.3, v1.6), so no earlier response can carry it."""
    hint_rounds = 0
    for i in range(8):
        rnd = player.new()
        h = player.hidden(rnd)
        assert set(rnd) == OPEN_ROUND_KEYS
        hint_rounds += h.settings["hint"]
        assert rnd["hint_on"] == h.settings["hint"]
        assert rnd["difficulty"] == h.settings["difficulty"]
        assert_decision_not_disclosed(rnd, h, allow_hint=True)

        good = i % 2 == 1  # alternate poor and good play: hint rounds and rule decisions
        qs = ([QUESTION_FOR[c] for c in CONDITIONS if c != h.customer.first_words_condition]
              if good else QUESTIONS[4:7])
        for q in qs:
            r = player.ask(rnd, q)
            assert r.status_code == 200
            assert_decision_not_disclosed(r.json(), h)
        refused = player.ask(rnd, qs[0])
        assert refused.status_code == 400
        assert_decision_not_disclosed(refused.json(), h)
        assert_decision_not_disclosed(client.get(f"/api/round/{rnd['round_id']}").json(), h,
                                      allow_hint=True)

        pick = h.shelf.correct_ids[0] if good else next(
            s for s in h.shelf.shade_ids if s not in h.shelf.correct_ids)
        res = player.recommend(rnd, pick).json()
        assert res["coach_memo"]["settings"] == h.settings
        assert res["coach_memo"]["decision"]["reason"] == h.decision["reason"]
        assert not set(all_keys(res)) & {"next", "upcoming"}
        assert not client.app.state.open_rounds  # nothing about the next round exists yet
    assert hint_rounds >= 1, "no hint round happened; the hint exception was not tested"


# --- the rule coach decides from browser history as in the experiments --------------

@pytest.mark.parametrize("user", ["A", "B", "C"])
@pytest.mark.parametrize("seed", [1, 2])
def test_rule_coach_from_browser_history_matches_experiment(user, seed):
    """Send the first k rounds of an experiment session as browser history (with the
    session's seed): round k+1 must get the same settings and decision, and the same
    customer and shelf, as in the experiment record."""
    expected = runner.run_session("rule_coach", user, seed, "check")
    c = TestClient(make_app(new_seed=lambda: seed))
    for k in range(len(expected)):
        history = json.loads(json.dumps(expected[:k], ensure_ascii=False))  # as localStorage
        r = c.post("/api/round/new", json={"player_id": "p1", "history": history})
        assert r.status_code == 200, r.text
        rnd = r.json()
        assert rnd["round"] == k + 1
        h = c.app.state.open_rounds[rnd["round_id"]]
        res = c.post(f"/api/round/{rnd['round_id']}/recommend",
                     json={"shade_id": h.shelf.shade_ids[0]}).json()
        got, want = res["record"], expected[k]
        assert got["settings"] == want["settings"], k
        assert got["decision"] == want["decision"], k
        assert got["customer"] == want["customer"], k
        assert got["shelf"] == want["shelf"], k
        assert got["seed"] == want["seed"] == seed
        if k:
            direct = coach_rule.decide(coach_view(expected[:k]), seed, k + 1)
            assert got["decision"]["reason"] == direct["reason"]


# --- several players at once --------------------------------------------------------

def play_two_rounds_alone(player_id, seed_list):
    """What one player gets with nobody else on the server."""
    it = iter(seed_list)
    p = Player(TestClient(make_app(new_seed=lambda: next(it))), player_id)
    out = []
    for _ in range(2):
        rnd = p.new()
        h = p.hidden(rnd)
        answers = [p.ask(rnd, q).json()["answer"] for q in QUESTIONS[:3]]
        out.append((rnd["first_words"], answers,
                    p.recommend(rnd, h.shelf.shade_ids[1]).json()["record"]))
    return out


def test_two_players_interleaved_do_not_affect_each_other():
    """Interleaved requests give exactly what each player would get alone."""
    seed_lists = {"x": [11, 12], "y": [21, 22]}
    pending = {"x": iter(seed_lists["x"]), "y": iter(seed_lists["y"])}
    current = {}
    c = TestClient(make_app(new_seed=lambda: next(pending[current["who"]])))
    x, y = Player(c, "x"), Player(c, "y")
    got = {"x": [], "y": []}
    for _ in range(2):
        current["who"] = "x"
        rx = x.new()
        current["who"] = "y"
        ry = y.new()
        assert rx["round_id"] != ry["round_id"]
        ax, ay = [], []
        for q in QUESTIONS[:3]:  # alternate x and y on every question
            ax.append(x.ask(rx, q).json()["answer"])
            ay.append(y.ask(ry, q).json()["answer"])
        hx, hy = x.hidden(rx), y.hidden(ry)
        recx = x.recommend(rx, hx.shelf.shade_ids[1]).json()["record"]
        # y's round is still open and unchanged after x finished
        assert [a["answer"] for a in c.get(f"/api/round/{ry['round_id']}").json()["asked"]] == ay
        recy = y.recommend(ry, hy.shelf.shade_ids[1]).json()["record"]
        got["x"].append((rx["first_words"], ax, recx))
        got["y"].append((ry["first_words"], ay, recy))

    for who in ("x", "y"):
        alone = play_two_rounds_alone(who, seed_lists[who])
        assert got[who] == alone


def test_many_players_in_threads():
    """Eight browsers play three rounds each at the same time; each gets its own rounds."""
    c = TestClient(create_app(coach_method="rule"))
    errors, players = [], [Player(c, f"t{i}") for i in range(8)]

    def run(p):
        try:
            for _ in range(3):
                rnd, h, qs, _, shade, res = p.play(questions=QUESTIONS[:2] + [QUESTIONS[5]],
                                                   pick="wrong")
                want = grade(h.customer.for_grading(), list(h.shelf.shade_ids), qs, shade)
                assert res["score"] == want.score
                assert res["record"]["player_id"] == p.player_id
        except Exception as exc:  # re-raised in the main thread below
            errors.append(exc)

    threads = [threading.Thread(target=run, args=(p,)) for p in players]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors, errors
    for p in players:
        assert [r["round"] for r in p.history] == [1, 2, 3]
        assert {r["player_id"] for r in p.history} == {p.player_id}
    assert not c.app.state.open_rounds


# --- restart: open rounds are in memory only ------------------------------------------

def test_unknown_round_id_after_restart_is_404():
    c1 = TestClient(make_app())
    p = Player(c1)
    p.play()
    rnd = p.new()
    assert p.ask(rnd, QUESTIONS[4]).status_code == 200

    c2 = TestClient(make_app())  # the server restarted: a new app, empty memory
    rid = rnd["round_id"]
    for resp in (c2.get(f"/api/round/{rid}"),
                 c2.post(f"/api/round/{rid}/ask", json={"question": QUESTIONS[0]}),
                 c2.post(f"/api/round/{rid}/recommend",
                         json={"shade_id": rnd["shelf"][0]["shade_id"]})):
        assert resp.status_code == 404
        assert resp.json() == {"detail": ROUND_NOT_FOUND}

    # The browser still has its finished round and starts round 2 on the new server.
    p.client = c2
    assert p.new()["round"] == 2


def test_open_rounds_are_capped(monkeypatch):
    monkeypatch.setattr(app_mod, "MAX_OPEN_ROUNDS", 3)
    c = TestClient(make_app())
    p = Player(c)
    ids = [p.new()["round_id"] for _ in range(5)]
    assert list(c.app.state.open_rounds) == ids[2:]
    assert c.get(f"/api/round/{ids[0]}").status_code == 404


# --- what the browser sends is checked --------------------------------------------------

def finished_history(n=2):
    return runner.run_session("rule_coach", "A", 3, "check")[:n]


@pytest.mark.parametrize("change", [
    lambda h: h.__setitem__(0, {**h[0], "round": 2}),
    lambda h: h.reverse(),
    lambda h: h[0]["settings"].__setitem__("customer_type", "아무 손님"),
    lambda h: h[0]["settings"].__setitem__("difficulty", "매우 어려움"),
    lambda h: h[0]["customer"].__setitem__("first_words_condition", "향"),
    lambda h: h[0]["questions"].__setitem__(0, "립스틱 좋아하세요?"),
    lambda h: h[0].pop("score"),
    lambda h: h[0]["violated_conditions"].append("향"),
])
def test_bad_history_is_refused(client, change):
    history = finished_history()
    change(history)
    r = client.post("/api/round/new", json={"player_id": "p1", "history": history})
    assert r.status_code == 422
    assert not client.app.state.open_rounds


@pytest.mark.parametrize("pid", ["", "a b", "x" * 65, "한글", "a/b"])
def test_bad_player_id_is_refused(client, pid):
    assert client.post("/api/round/new", json={"player_id": pid, "history": []}).status_code == 422


def test_too_long_history_is_refused(client):
    one = finished_history(1)[0]
    history = [{**one, "round": i + 1} for i in range(app_mod.MAX_HISTORY_ROUNDS + 1)]
    r = client.post("/api/round/new", json={"player_id": "p1", "history": history})
    assert r.status_code == 422


# --- records: never read; RECORDS_DIR only gets a copy ----------------------------------

def test_no_records_dir_writes_nothing(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    c = TestClient(make_app())
    assert c.app.state.plays_file is None
    Player(c).play()
    assert list(tmp_path.iterdir()) == []


def test_records_dir_gets_each_record_and_is_never_read(tmp_path):
    plays = tmp_path / "records" / "plays.jsonl"
    plays.parent.mkdir()
    plays.write_text("this is not json\n", encoding="utf-8")  # reading it would fail
    c = TestClient(make_app(records_dir=tmp_path / "records"))
    p = Player(c)
    res1 = p.play()[-1]
    res2 = p.play(questions=[], pick="wrong")[-1]
    lines = plays.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "this is not json"
    assert [json.loads(l) for l in lines[1:]] == [res1["record"], res2["record"]]
    assert res2["record"]["round"] == 2  # from the browser history, not the file


def test_records_dir_from_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("RECORDS_DIR", str(tmp_path / "env_records"))
    c = TestClient(make_app())
    Player(c).play()
    lines = (tmp_path / "env_records" / "plays.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1


# --- score equals the grader, record has SPEC 14.1 fields ------------------------------

@pytest.mark.parametrize("how,pick", [("all", "correct"), ("none", "wrong"), ("mixed", "wrong")])
def test_score_matches_grader(player, how, pick):
    qs = {"all": None, "none": [], "mixed": [QUESTIONS[0], QUESTIONS[5]]}[how]
    rnd, h, asked, answers, shade, res = player.play(questions=qs, pick=pick)
    expected = grade(h.customer.for_grading(), list(h.shelf.shade_ids), asked, shade)
    assert res["score"] == expected.score
    assert res["violated_conditions"] == expected.violated_conditions
    assert res["is_correct"] == expected.is_correct
    assert res["asked_conditions"] == expected.asked_conditions
    assert res["record"]["score"] == expected.score
    labels = shade_conditions(load_shades()[shade])
    assert expected.violated_conditions == [c for c in CONDITIONS
                                            if labels[c] != h.customer.conditions[c]]


def test_record_has_every_spec_14_field(player):
    player.play()
    player.play(questions=[], pick="wrong")
    for rec in player.history:
        assert set(rec) == SPEC_14_FIELDS
        assert rec["run_id"] == "game"
        assert rec["method"] == "rule_coach"
        assert rec["player_id"] == "p1"
        assert isinstance(rec["seed"], int)
        assert set(rec["settings"]) == set(SETTINGS_KEYS)
        assert set(rec["decision"]) == {"decider", "target_weakness", "reason",
                                        "type_matches_target", "ai_original", "invalid_reasons",
                                        "ai_trace"}
        assert set(rec["customer"]) == {"conditions", "first_words_condition", "first_words"}
        assert set(rec["customer"]["conditions"]) == set(CONDITIONS)
        assert len(rec["shelf"]) == 9
        assert set(rec["score"]) == {"recommendation", "questions", "total"}
    r1, r2 = player.history
    assert r1["decision"]["decider"] == "start" and r1["decision"]["type_matches_target"] is None
    assert r2["decision"]["decider"] == "rule"
    assert r1["seed"] != r2["seed"]


def test_default_seed_is_fresh_each_round():
    p = Player(TestClient(create_app(coach_method="rule")))
    p.play()
    p.play()
    assert p.history[0]["seed"] != p.history[1]["seed"]


# --- coach method setting --------------------------------------------------------------

def test_coach_method_ai_starts(monkeypatch):
    # The AI coach itself is tested in tests/test_coach_ai.py (fake AI only).
    monkeypatch.setattr(coach_ai, "ENV_FILE", None)   # never read the real .env
    for name in coach_ai.ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    assert create_app(coach_method="ai").state.coach_method == "ai"


def test_unknown_coach_method_is_refused():
    with pytest.raises(ValueError):
        create_app(coach_method="magic")


def test_coach_method_from_environment(monkeypatch):
    monkeypatch.setattr(coach_ai, "ENV_FILE", None)
    for name in coach_ai.ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("COACH_METHOD", "ai")
    assert create_app().state.coach_method == "ai"
    monkeypatch.setenv("COACH_METHOD", "rule")
    assert create_app().state.coach_method == "rule"
