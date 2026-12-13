"""Web API for one local player (SPEC 1, 7, 8, 11, 14; acceptance criterion 5).

The game rules are the ones in backend/game/; this module only wires them to HTTP
and keeps the state on disk:

  records/plays.jsonl   finished rounds, one SPEC 14.1 line each (append only)
  records/state.json    the round in progress (if any) and the coach decision
                        for the next round (if it was already made)

The round in progress is stored as (seed, round number, settings, decision,
questions). The customer, the shelf and the answers are rebuilt from those with
the same seeded functions, so a reload or a server restart continues the same round.

Screen disclosure rule (SPEC 14.3): while a round is open, the browser gets only
the difficulty, whether the hint is on, and the hint sentence (hint rounds only),
besides the first words, answers and shelf. The round's customer type, target
weakness, reason and decider, and the four hidden conditions and the correct shades,
are disclosed only in the recommendation result. The next round's decision is made
right after the recommendation and kept on the server only; no response carries it
before that round is over.

Coach method: environment variable COACH_METHOD, default "rule". "ai" is a slot
for the AI coach; it is not implemented yet and the app refuses to start with it.

The built screen (frontend/dist, made by `npm run build`) is served from the same
server at /, so one server opens the whole game. /api is unchanged. Without a build,
/ answers 404 with a note saying how to build; /api works either way.

Run (one server):  scripts/start.sh            -> http://localhost:8000
Run (development): .venv/bin/uvicorn backend.app:app --reload --port 8000
                   plus `npm run dev` in frontend/ -> http://localhost:5173
"""
import json
import os
import secrets
import threading
from dataclasses import dataclass
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .game import coach_rule
from .game.coach import (
    DECIDER_AI,
    DECIDER_FALLBACK,
    DECIDER_RULE,
    DECIDER_START,
    NONE,
    START_DIFFICULTY,
    START_REASON,
    coach_view,
    validate_decision,
)
from .game.customer import answer_question, generate_customer, make_answer_rng
from .game.grading import (
    CONDITION_QUESTIONS,
    MAX_QUESTIONS,
    UNRELATED_QUESTIONS,
    GradingInputError,
    grade,
)
from .game.inventory import CONDITIONS, ROOT, load_shades
from .game.records import append_play, build_record, read_jsonl
from .game.round import RoundResult
from .game.shelf import build_shelf, store_labels

PLAYER_ID = "local"
# SPEC 14.1 asks for an "실험 실행 id" in every line. Real games are not an experiment
# run; decided here (not in SPEC): they all use this fixed id.
GAME_RUN_ID = "game"
DEFAULT_RECORDS_DIR = ROOT / "records"
DEFAULT_STATIC_DIR = ROOT / "frontend" / "dist"
NOT_BUILT = "화면이 빌드되지 않았습니다. `cd frontend && npm run build` 후 서버를 다시 켜세요."

# SPEC 4.1 then 4.2, in table order.
QUESTIONS = list(CONDITION_QUESTIONS) + list(UNRELATED_QUESTIONS)

# Decided here (not in SPEC): a real game's seed is a fresh random integer in [0, 2**31).
SEED_LIMIT = 2 ** 31


def hint_sentence(customer_type):
    """SPEC 7: "이 손님은 ○○형 같아요" (customer type names already end in 형)."""
    return f"이 손님은 {customer_type} 같아요"


# --- coach methods ---------------------------------------------------------------

@dataclass(frozen=True)
class CoachMethod:
    record_name: str        # SPEC 14.1 method name
    decide: object          # decide(history, seed, next_round) -> decision dict
    decider: str            # SPEC 14.1 decider for its own valid decisions
    fallback_to_rule: bool  # True for the AI coach (SPEC 11.3)


def _ai_decide_not_ready(history, seed, next_round):
    raise NotImplementedError("AI coach is not implemented yet")


COACH_METHODS = {
    "rule": CoachMethod("rule_coach", coach_rule.decide, DECIDER_RULE, fallback_to_rule=False),
    # Slot for the AI coach: replace decide with the real function; invalid answers
    # fall back to the rule coach and are recorded (SPEC 11.3, 14.1).
    "ai": CoachMethod("ai_coach", _ai_decide_not_ready, DECIDER_AI, fallback_to_rule=True),
}
READY_METHODS = {"rule"}


def _jsonable(value):
    try:
        json.dumps(value)
        return value
    except (TypeError, ValueError):
        return repr(value)


# --- storage -----------------------------------------------------------------------

class Store:
    def __init__(self, records_dir):
        self.dir = Path(records_dir)
        self.plays = self.dir / "plays.jsonl"
        self.state_file = self.dir / "state.json"

    def finished(self):
        """This player's finished rounds, oldest first."""
        if not self.plays.exists():
            return []
        rows = [r for r in read_jsonl(self.plays) if r["player_id"] == PLAYER_ID]
        return sorted(rows, key=lambda r: r["round"])

    def load_state(self):
        if not self.state_file.exists():
            return {"current": None, "next": None}
        with open(self.state_file, encoding="utf-8") as f:
            state = json.load(f)
        # If the server stopped between writing plays.jsonl and state.json, the
        # "current" round is already recorded: drop it instead of grading it twice.
        cur = state.get("current")
        finished = self.finished()
        if cur is not None and finished and cur["round"] <= finished[-1]["round"]:
            state["current"] = None
        return state

    def save_state(self, state):
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.state_file.with_suffix(".json.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.state_file)  # never leave a half-written state file

    def append(self, record):
        append_play(record, self.plays)


# --- rebuilding a round from its stored seed ---------------------------------------

@dataclass
class LiveRound:
    stored: dict        # the "current" entry of state.json
    customer: object    # GeneratedCustomer
    shelf: object       # Shelf
    answers: list       # answers to stored["questions"], in order
    answer_rng: object  # positioned after those answers


def rebuild(stored):
    """Customer, shelf and answers from (seed, round, settings, questions)."""
    seed, round_no = stored["seed"], stored["round"]
    settings = stored["settings"]
    # Round 1 draws its customer type (SPEC 11.4): pass None so the draws match.
    type_arg = None if stored["decision"]["decider"] == DECIDER_START else settings["customer_type"]
    customer = generate_customer(seed, round_no, type_arg, settings["difficulty"])
    if customer.type != settings["customer_type"]:
        raise RuntimeError(f"stored round {round_no} does not rebuild: customer type differs")
    shelf = build_shelf(seed, round_no, customer.type, customer.conditions, settings["difficulty"])
    rng = make_answer_rng(seed, round_no)
    answers = [answer_question(customer, q, rng) for q in stored["questions"]]
    return LiveRound(stored, customer, shelf, answers, rng)


def shelf_cards(shade_ids):
    shades = load_shades()
    cards = []
    for sid in shade_ids:
        s = shades[sid]
        cards.append({
            "shade_id": sid,
            "hex": s["hex"],
            "labels": store_labels(sid),  # SPEC 6.6, {condition: store label}
            "brand": s["brand"],
            "product_name": s["product_name"],
            "shade_name": s["shade_name"],
        })
    return cards


def public_round(live):
    """What the player may see while the round is open (SPEC 14.3). Nothing hidden here."""
    st = live.stored
    return {
        "round": st["round"],
        "first_words": live.customer.first_words,
        "hint": hint_sentence(st["settings"]["customer_type"]) if st["settings"]["hint"] else None,
        "questions": QUESTIONS,
        "max_questions": MAX_QUESTIONS,
        "asked": [{"question": q, "answer": a} for q, a in zip(st["questions"], live.answers)],
        "shelf": shelf_cards(live.shelf.shade_ids),
        "difficulty": st["settings"]["difficulty"],
        "hint_on": st["settings"]["hint"],
    }


def public_decision(decision):
    return {
        "decided_by": decision["decider"],
        "target_weakness": decision["target_weakness"],
        "reason": decision["reason"],
    }


def coach_memo(entry):
    """A finished round's settings and the decision that set them (results only)."""
    return {"round": entry["round"], "settings": dict(entry["settings"]),
            "decision": public_decision(entry["decision"])}


def round_summary(rec):
    return {
        "round": rec["round"],
        "seed": rec["seed"],
        "settings": rec["settings"],
        "decision": {"decided_by": rec["decision"]["decider"],
                     "target_weakness": rec["decision"]["target_weakness"],
                     "reason": rec["decision"]["reason"]},
        "first_words": rec["customer"]["first_words"],
        "questions": rec["questions"],
        "recommended_shade_id": rec["recommended_shade_id"],
        "is_correct": rec["is_correct"],
        "violated_conditions": rec["violated_conditions"],
        "score": rec["score"],
    }


# --- the app -------------------------------------------------------------------------

class AskBody(BaseModel):
    question: str


class RecommendBody(BaseModel):
    shade_id: str


def create_app(records_dir=None, coach_method=None, new_seed=None, static_dir=None):
    """records_dir: where plays.jsonl and state.json live (tests pass a temp folder).
    coach_method: "rule" or "ai"; default env COACH_METHOD, else "rule".
    new_seed: () -> int, for tests; default a fresh random seed per round.
    static_dir: the built screen; default env FRONTEND_DIST, else frontend/dist.
    """
    method_name = coach_method or os.environ.get("COACH_METHOD", "rule")
    if method_name not in COACH_METHODS:
        raise ValueError(f"COACH_METHOD={method_name!r}; known: {sorted(COACH_METHODS)}")
    if method_name not in READY_METHODS:
        raise NotImplementedError(f"COACH_METHOD={method_name!r} is not implemented yet; use 'rule'")
    method = COACH_METHODS[method_name]
    store = Store(records_dir or os.environ.get("RECORDS_DIR") or DEFAULT_RECORDS_DIR)
    make_seed = new_seed or (lambda: secrets.randbelow(SEED_LIMIT))
    lock = threading.Lock()  # one player, but requests may overlap (double clicks)

    app = FastAPI(title="Beauty Counter Game")
    app.state.store = store
    app.state.coach_method = method_name

    def decide_next(finished):
        """Settings for the round after `finished`, with a fresh seed (SPEC 11, 12)."""
        seed = make_seed()
        round_no = (finished[-1]["round"] if finished else 0) + 1
        if not finished:
            # SPEC 11.4: start setting; the customer type is drawn from the seed.
            customer = generate_customer(seed, round_no, None, START_DIFFICULTY)
            decision = {"customer_type": customer.type, "difficulty": START_DIFFICULTY,
                        "hint": False, "level_up": False, "target_weakness": NONE,
                        "reason": START_REASON}
            decider, ai_original, invalid = DECIDER_START, None, None
        else:
            history = coach_view(finished)
            previous = finished[-1]["settings"]["difficulty"]
            ai_original = invalid = None
            try:
                raw = method.decide(history, seed, round_no)
                ok, why = validate_decision(raw, previous)
            except Exception as exc:  # an AI call that fails is also an answer outside the options
                if not method.fallback_to_rule:
                    raise
                raw, ok, why = None, False, [f"{type(exc).__name__}: {exc}"]
            if ok:
                decision, decider = raw, method.decider
            elif method.fallback_to_rule:
                decision = coach_rule.decide(history, seed, round_no)
                decider, ai_original, invalid = DECIDER_FALLBACK, _jsonable(raw), why
            else:
                raise RuntimeError(f"{method_name} coach made an invalid decision: {why}")
        return {
            "round": round_no,
            "seed": seed,
            "settings": {k: decision[k] for k in ("customer_type", "difficulty", "hint", "level_up")},
            "decision": {"decider": decider, "target_weakness": decision["target_weakness"],
                         "reason": decision["reason"], "ai_original": ai_original,
                         "invalid_reasons": invalid},
            "questions": [],
        }

    def open_round(round_id):
        state = store.load_state()
        cur = state["current"]
        if cur is None or cur["round"] != round_id:
            raise HTTPException(404, f"round {round_id} is not the round in progress")
        return state, rebuild(cur)

    @app.post("/api/round/new")
    def new_round():
        with lock:
            state = store.load_state()
            if state["current"] is not None:
                raise HTTPException(409, f"round {state['current']['round']} is still in progress")
            finished = store.finished()
            entry = state["next"]
            expected = (finished[-1]["round"] if finished else 0) + 1
            if entry is None or entry["round"] != expected:
                entry = decide_next(finished)
            live = rebuild(entry)  # fails here, before saving, if the round cannot be made
            store.save_state({"current": entry, "next": None})
            return public_round(live)

    @app.post("/api/round/{round_id}/ask")
    def ask(round_id: int, body: AskBody):
        with lock:
            state, live = open_round(round_id)
            asked = live.stored["questions"]
            if body.question not in QUESTIONS:
                raise HTTPException(400, "question is not in the list (SPEC 4)")
            if body.question in asked:
                raise HTTPException(400, "this question was already asked (SPEC 4.3)")
            if len(asked) >= MAX_QUESTIONS:
                raise HTTPException(400, f"at most {MAX_QUESTIONS} questions (SPEC 1)")
            answer = answer_question(live.customer, body.question, live.answer_rng)
            asked.append(body.question)
            store.save_state(state)
            return {"round": round_id, "question": body.question, "answer": answer,
                    "questions_left": MAX_QUESTIONS - len(asked)}

    @app.post("/api/round/{round_id}/recommend")
    def recommend(round_id: int, body: RecommendBody):
        with lock:
            state, live = open_round(round_id)
            st = live.stored
            try:
                result = grade(live.customer.for_grading(), list(live.shelf.shade_ids),
                               list(st["questions"]), body.shade_id)
            except GradingInputError as exc:
                raise HTTPException(400, str(exc))
            round_result = RoundResult(
                user=PLAYER_ID, seed=st["seed"], round_no=st["round"],
                difficulty=st["settings"]["difficulty"], customer=live.customer,
                shelf=live.shelf, questions=list(st["questions"]), answers=list(live.answers),
                recommended_shade_id=body.shade_id, grade=result)
            decision = {"level_up": st["settings"]["level_up"],
                        "target_weakness": st["decision"]["target_weakness"],
                        "reason": st["decision"]["reason"]}
            record = build_record(
                run_id=GAME_RUN_ID, method=method.record_name, round_result=round_result,
                player_id=PLAYER_ID, decision=decision, decider=st["decision"]["decider"],
                hint=st["settings"]["hint"], ai_original=st["decision"]["ai_original"],
                invalid_reasons=st["decision"]["invalid_reasons"])
            # The round is over: decide the next one now and keep it on the server only
            # (SPEC 14.3). Decided before writing, so a coach error leaves nothing half done.
            nxt = decide_next(store.finished() + [record])
            store.append(record)
            store.save_state({"current": None, "next": nxt})
            return {
                "round": st["round"],
                "recommended_shade_id": body.shade_id,
                "is_correct": result.is_correct,
                "score": result.score,
                "asked_conditions": result.asked_conditions,
                "violated_conditions": result.violated_conditions,
                "mistake_conditions": result.mistake_conditions,
                "correct_shade_ids": list(live.shelf.correct_ids),
                "customer": {"type": live.customer.type,
                             "conditions": dict(live.customer.conditions),
                             "first_words_condition": live.customer.first_words_condition},
                # Coach memo: why this round was set this way (the decision just played).
                "coach_memo": coach_memo(st),
            }

    @app.get("/api/history")
    def history():
        with lock:
            state = store.load_state()
            finished = store.finished()
            current = public_round(rebuild(state["current"])) if state["current"] else None
            return {"coach_method": method_name,
                    "conditions": list(CONDITIONS),
                    "finished": [round_summary(r) for r in finished],
                    "current": current}

    # Any other /api path is a JSON 404 from the API, never a file from the screen.
    @app.api_route("/api/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                   include_in_schema=False)
    def api_not_found(rest: str):
        raise HTTPException(404, f"no API at /api/{rest}")

    # The built screen. Mounted last, so every route above is matched first.
    static = Path(static_dir or os.environ.get("FRONTEND_DIST") or DEFAULT_STATIC_DIR)
    app.state.static_dir = static
    if (static / "index.html").is_file():
        app.mount("/", StaticFiles(directory=static, html=True), name="screen")
    else:
        @app.get("/", include_in_schema=False)
        def not_built():
            return PlainTextResponse(NOT_BUILT, status_code=404)

    return app


def _app_from_env():
    return create_app()


app = _app_from_env()
