"""Web API (SPEC 1, 7, 8, 11, 14; acceptance criterion 5).

The game rules are the ones in backend/game/; this module only wires them to HTTP.

Where things are kept (SPEC 14.1, 14.3, v1.6):
  - Finished rounds: in the player's browser (localStorage). When a new round is
    made, the browser sends them; the coach decides from coach_view() of them.
  - The round in progress: in this server's memory only, under a random round id,
    so several players at once never mix. A restart forgets it; requests with an
    unknown round id get 404 and the screen asks the player to start a new round.
  - The server never reads records/ to run the game. Only when RECORDS_DIR is set
    does it append each finished round to RECORDS_DIR/plays.jsonl, for analysis.

Screen disclosure rule (SPEC 14.3): while a round is open, the browser gets only
the difficulty, whether the hint is on, and the hint sentence (hint rounds only),
besides the first words, answers and shelf. The round's customer type, target
weakness, reason and decider, the four hidden conditions and the correct shades are
disclosed only in the recommendation result.

Coach method: environment variable COACH_METHOD, default "rule". With "ai" the AI
coach (SPEC 11.5) decides from LLM_* settings (environment or .env). Without them
the server still starts and the rule coach decides every round as a fallback;
/api/config and the coach memo say so. The key is never sent to the browser.

The end-of-day journal (SPEC 18.11, backend/game/day_journal.py) is separate from the
coach: its own prompt, at most one AI call per day, never used for a decision. With
COACH_METHOD=rule or without settings it is a code-made memo.

The built screen (frontend/dist) is served at /, so one server opens the whole game.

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
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from .game import coach_ai, coach_rule, day_journal, presentation
from .game.coach import (
    CUSTOMER_TYPE_OPTIONS,
    DECIDER_AI,
    DECIDER_FALLBACK,
    DECIDER_RULE,
    DECIDER_RANDOM,
    DECIDER_START,
    DIFFICULTY_OPTIONS,
    NONE,
    START_DIFFICULTY,
    START_REASON,
    WEAKNESSES,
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
from .game.records import append_play, build_record
from .game.round import RoundResult
from .game.shelf import build_shelf, store_labels

# SPEC 14.1 asks for an "실험 실행 id" in every line. Real games are not an experiment
# run; decided here (not in SPEC): they all use this fixed id.
GAME_RUN_ID = "game"
DEFAULT_STATIC_DIR = ROOT / "frontend" / "dist"
NOT_BUILT = "화면이 빌드되지 않았습니다. `cd frontend && npm run build` 후 서버를 다시 켜세요."

# SPEC 4.1 then 4.2, in table order.
QUESTIONS = list(CONDITION_QUESTIONS) + list(UNRELATED_QUESTIONS)

# Decided here (not in SPEC): a real game's seed is a fresh random integer in [0, 2**31).
SEED_LIMIT = 2 ** 31
# Decided here (not in SPEC): limits that keep one server safe with many players.
MAX_OPEN_ROUNDS = 1000      # open rounds kept in memory; the oldest is dropped beyond this
MAX_HISTORY_ROUNDS = 1000   # finished rounds a browser may send with a new-round request
MAX_JOURNALS = 1000         # day journals kept in memory (SPEC 18.11); the oldest is dropped
ROUND_NOT_FOUND = "round not found"  # the screen shows "판이 끊겼어요..." for this 404
DECIDERS = (DECIDER_START, DECIDER_AI, DECIDER_RULE, DECIDER_FALLBACK, DECIDER_RANDOM)  # SPEC 14.1


def hint_sentence(customer_type):
    """SPEC 7: "이 손님은 ○○형 같아요" (customer type names already end in 형)."""
    return f"이 손님은 {customer_type} 같아요"


# --- coach methods ---------------------------------------------------------------

@dataclass(frozen=True)
class CoachMethod:
    record_name: str        # SPEC 14.1 method name
    decide: object          # decide(history, seed, next_round) -> decision dict (or coach_ai.AIAnswer)
    decider: str            # SPEC 14.1 decider for its own valid decisions
    fallback_to_rule: bool  # True for the AI coach (SPEC 11.3)


COACH_METHOD_NAMES = ("rule", "ai")


def _jsonable(value):
    try:
        json.dumps(value)
        return value
    except (TypeError, ValueError):
        return repr(value)


# --- what the browser sends back: finished rounds (only the coach-view fields) -------

Condition = Literal[CONDITIONS]


class PastSettings(BaseModel):
    customer_type: Literal[CUSTOMER_TYPE_OPTIONS]
    difficulty: Literal[DIFFICULTY_OPTIONS]
    hint: bool
    level_up: bool


class PastCustomer(BaseModel):
    first_words_condition: Condition


class PastScore(BaseModel):
    recommendation: int
    questions: int
    total: int


class PastRound(BaseModel):
    """One finished round as stored in the browser (a SPEC 14.1 record).

    Only the fields coach_view() reads are checked and kept; the rest is ignored.
    """
    model_config = ConfigDict(extra="ignore")
    round: int = Field(ge=1)
    settings: PastSettings
    customer: PastCustomer
    questions: list[Literal[tuple(QUESTIONS)]] = Field(max_length=MAX_QUESTIONS)
    asked_conditions: list[Condition] = Field(max_length=MAX_QUESTIONS)
    recommended_shade_id: str
    is_correct: bool
    violated_conditions: list[Condition] = Field(max_length=len(CONDITIONS))
    score: PastScore


class NewRoundBody(BaseModel):
    # Made by the browser and kept in its localStorage; not a secret, no personal data.
    player_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    history: list[PastRound] = Field(default_factory=list, max_length=MAX_HISTORY_ROUNDS)


class DayDecision(BaseModel):
    model_config = ConfigDict(extra="ignore")
    decider: Literal[DECIDERS]
    target_weakness: Literal[WEAKNESSES]
    reason: str
    ai_trace: dict | None = None


class DayRound(PastRound):
    """A finished round for the end-of-day summary (SPEC 18.6): the coach-view fields
    plus the decision that set it (shown in the summary, as in each round's result)."""
    decision: DayDecision


class DaySummaryBody(BaseModel):
    history: list[DayRound] = Field(default_factory=list, max_length=MAX_HISTORY_ROUNDS)
    day: int | None = Field(default=None, ge=1)


class DayJournalBody(BaseModel):
    """SPEC 18.11: the browser's finished rounds and the closed day to write about."""
    history: list[PastRound] = Field(default_factory=list, max_length=MAX_HISTORY_ROUNDS)
    day: int = Field(ge=1)


class RestartBody(BaseModel):
    scope: Literal[presentation.RESTART_DAY, presentation.RESTART_ALL]
    history: list[PastRound] = Field(default_factory=list, max_length=MAX_HISTORY_ROUNDS)


class AskBody(BaseModel):
    question: str


class RecommendBody(BaseModel):
    shade_id: str


# --- an open round ---------------------------------------------------------------------

@dataclass
class OpenRound:
    round_id: str
    player_id: str
    round_no: int
    seed: int
    settings: dict      # customer_type, difficulty, hint, level_up
    decision: dict      # decider, target_weakness, reason, ai_original, invalid_reasons, ai_trace
    customer: object    # GeneratedCustomer
    shelf: object       # Shelf
    answer_rng: object
    questions: list
    answers: list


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


def public_round(r):
    """What the player may see while the round is open (SPEC 14.3). Nothing hidden here."""
    return {
        "round_id": r.round_id,
        "round": r.round_no,
        "first_words": r.customer.first_words,
        "hint": hint_sentence(r.settings["customer_type"]) if r.settings["hint"] else None,
        "questions": QUESTIONS,
        "max_questions": MAX_QUESTIONS,
        "asked": [{"question": q, "answer": a} for q, a in zip(r.questions, r.answers)],
        "shelf": shelf_cards(r.shelf.shade_ids),
        "difficulty": r.settings["difficulty"],
        "hint_on": r.settings["hint"],
        # SPEC 18 (presentation only): where this customer falls in the day, and the
        # customer's picture, drawn from (seed, round) only, never from the customer type.
        "day": presentation.day_position(r.round_no),
        "look": presentation.customer_look(r.seed, r.round_no),
    }


def coach_memo(r):
    """Why this round was set this way (results only, SPEC 14.3).

    fallback_reason: why the rule coach decided in place of the AI coach, else None.
    """
    trace = r.decision.get("ai_trace") or {}
    return {"round": r.round_no, "settings": dict(r.settings),
            "decision": {"decided_by": r.decision["decider"],
                         "target_weakness": r.decision["target_weakness"],
                         "reason": r.decision["reason"],
                         "fallback_reason": (trace.get("fallback_reason")
                                             if r.decision["decider"] == DECIDER_FALLBACK
                                             else None)}}


# --- the app -------------------------------------------------------------------------

def create_app(records_dir=None, coach_method=None, new_seed=None, static_dir=None,
               new_round_id=None, ai_coach=None):
    """records_dir: if given (or env RECORDS_DIR), finished rounds are appended to
        records_dir/plays.jsonl for analysis. Never read to run the game.
    coach_method: "rule" or "ai"; default env COACH_METHOD, else "rule".
    new_seed: () -> int, for tests; default a fresh random seed per round.
    static_dir: the built screen; default env FRONTEND_DIST, else frontend/dist.
    new_round_id: () -> str, for tests; default a random URL-safe id.
    ai_coach: a coach_ai.AICoach, for tests; default made from LLM_* settings
        (environment, then .env) when the method is "ai".
    """
    method_name = coach_method or os.environ.get("COACH_METHOD", "rule")
    if method_name not in COACH_METHOD_NAMES:
        raise ValueError(f"COACH_METHOD={method_name!r}; known: {sorted(COACH_METHOD_NAMES)}")
    ai = None
    if method_name == "rule":
        method = CoachMethod("rule_coach", coach_rule.decide, DECIDER_RULE, fallback_to_rule=False)
    else:
        ai = ai_coach or coach_ai.AICoach.from_env()
        method = CoachMethod("ai_coach", ai.decide, DECIDER_AI, fallback_to_rule=True)
    records = records_dir or os.environ.get("RECORDS_DIR")
    plays_file = Path(records) / "plays.jsonl" if records else None
    make_seed = new_seed or (lambda: secrets.randbelow(SEED_LIMIT))
    make_id = new_round_id or (lambda: secrets.token_urlsafe(16))

    open_rounds = {}          # round id -> OpenRound, oldest first
    lock = threading.Lock()   # requests run in a thread pool
    journals = {}             # SPEC 18.11: facts text -> journal, oldest first
    journal_locks = {}        # facts text -> lock, so one day's journal calls the AI once

    app = FastAPI(title="Perfect Match")
    app.state.coach_method = method_name
    app.state.ai_coach = ai
    app.state.plays_file = plays_file
    app.state.open_rounds = open_rounds
    app.state.journals = journals

    def decide(history, seed, round_no):
        """Settings and decision for round `round_no` (SPEC 11, 12)."""
        if not history:
            # SPEC 11.4: start setting; the customer type is drawn from the seed.
            customer = generate_customer(seed, round_no, None, START_DIFFICULTY)
            decision = {"customer_type": customer.type, "difficulty": START_DIFFICULTY,
                        "hint": False, "level_up": False, "target_weakness": NONE,
                        "reason": START_REASON}
            return decision, DECIDER_START, None, None, None
        view = coach_view(history)
        previous = history[-1]["settings"]["difficulty"]
        trace = None
        try:
            raw = method.decide(view, seed, round_no)
            if isinstance(raw, coach_ai.AIAnswer):
                raw, trace = raw.decision, raw.trace
            ok, why = validate_decision(raw, previous)
            if trace is not None and trace["error"]:
                ok, why = False, [trace["error"]]
        except Exception as exc:  # a failed AI call is also an answer outside the options
            if not method.fallback_to_rule:
                raise
            # The AI coach catches its own errors; this is a last guard. No message text,
            # so nothing from the request (never the key) can reach a record.
            raw, ok, why = None, False, [f"AI 코치 오류: {type(exc).__name__}"]
            trace = coach_ai.new_trace()
            trace["error"] = why[0]
        if trace is not None:
            trace = coach_ai.finish_trace(trace, ok, why)
        if ok:
            return raw, method.decider, None, None, trace
        if method.fallback_to_rule:
            return (coach_rule.decide(view, seed, round_no), DECIDER_FALLBACK, _jsonable(raw),
                    why, trace)
        raise RuntimeError(f"{method_name} coach made an invalid decision: {why}")

    def get_open(round_id):
        r = open_rounds.get(round_id)
        if r is None:
            raise HTTPException(404, ROUND_NOT_FOUND)
        return r

    @app.get("/api/config")
    def config():
        if ai is None:
            return {"coach_method": method_name}
        return {"coach_method": method_name, "ai": ai.status()}

    def check_rounds_in_order(history):
        rounds = [h["round"] for h in history]
        if rounds != list(range(1, len(rounds) + 1)):
            raise HTTPException(422, "history rounds must be 1, 2, 3, ... in order")

    @app.post("/api/round/new")
    def new_round(body: NewRoundBody):
        history = [h.model_dump() for h in body.history]
        check_rounds_in_order(history)
        round_no = len(history) + 1
        seed = make_seed()
        decision, decider, ai_original, invalid, ai_trace = decide(history, seed, round_no)
        settings = {k: decision[k] for k in ("customer_type", "difficulty", "hint", "level_up")}
        type_arg = None if decider == DECIDER_START else settings["customer_type"]
        customer = generate_customer(seed, round_no, type_arg, settings["difficulty"])
        shelf = build_shelf(seed, round_no, customer.type, customer.conditions, settings["difficulty"])
        r = OpenRound(
            round_id=make_id(), player_id=body.player_id, round_no=round_no, seed=seed,
            settings=settings,
            decision={"decider": decider, "target_weakness": decision["target_weakness"],
                      "reason": decision["reason"], "ai_original": ai_original,
                      "invalid_reasons": invalid, "ai_trace": ai_trace},
            customer=customer, shelf=shelf, answer_rng=make_answer_rng(seed, round_no),
            questions=[], answers=[])
        with lock:
            if r.round_id in open_rounds:
                raise RuntimeError("round id collision")
            open_rounds[r.round_id] = r
            while len(open_rounds) > MAX_OPEN_ROUNDS:
                open_rounds.pop(next(iter(open_rounds)))
        return public_round(r)

    @app.get("/api/round/{round_id}")
    def get_round(round_id: str):
        with lock:
            return public_round(get_open(round_id))

    @app.post("/api/round/{round_id}/ask")
    def ask(round_id: str, body: AskBody):
        with lock:
            r = get_open(round_id)
            if body.question not in QUESTIONS:
                raise HTTPException(400, "question is not in the list (SPEC 4)")
            if body.question in r.questions:
                raise HTTPException(400, "this question was already asked (SPEC 4.3)")
            if len(r.questions) >= MAX_QUESTIONS:
                raise HTTPException(400, f"at most {MAX_QUESTIONS} questions (SPEC 1)")
            answer = answer_question(r.customer, body.question, r.answer_rng)
            r.questions.append(body.question)
            r.answers.append(answer)
            return {"round_id": round_id, "round": r.round_no, "question": body.question,
                    "answer": answer, "questions_left": MAX_QUESTIONS - len(r.questions)}

    @app.post("/api/round/{round_id}/recommend")
    def recommend(round_id: str, body: RecommendBody):
        with lock:
            r = get_open(round_id)
            try:
                result = grade(r.customer.for_grading(), list(r.shelf.shade_ids),
                               list(r.questions), body.shade_id)
            except GradingInputError as exc:
                raise HTTPException(400, str(exc))
            open_rounds.pop(round_id)  # the round is over
        round_result = RoundResult(
            user=r.player_id, seed=r.seed, round_no=r.round_no,
            difficulty=r.settings["difficulty"], customer=r.customer, shelf=r.shelf,
            questions=list(r.questions), answers=list(r.answers),
            recommended_shade_id=body.shade_id, grade=result)
        record = build_record(
            run_id=GAME_RUN_ID, method=method.record_name, round_result=round_result,
            player_id=r.player_id,
            decision={"level_up": r.settings["level_up"],
                      "target_weakness": r.decision["target_weakness"],
                      "reason": r.decision["reason"]},
            decider=r.decision["decider"], hint=r.settings["hint"],
            ai_original=r.decision["ai_original"], invalid_reasons=r.decision["invalid_reasons"],
            ai_trace=r.decision["ai_trace"])
        if plays_file is not None:
            with lock:
                append_play(record, plays_file)
        return {
            "round_id": round_id,
            "round": r.round_no,
            "recommended_shade_id": body.shade_id,
            "is_correct": result.is_correct,
            "score": result.score,
            "asked_conditions": result.asked_conditions,
            "violated_conditions": result.violated_conditions,
            "mistake_conditions": result.mistake_conditions,
            "correct_shade_ids": list(r.shelf.correct_ids),
            "customer": {"type": r.customer.type,
                         "conditions": dict(r.customer.conditions),
                         "first_words_condition": r.customer.first_words_condition},
            # Coach memo: why this round was set this way (the decision just played).
            "coach_memo": coach_memo(r),
            # SPEC 18.7: one line per question, then the hidden conditions not asked.
            "question_feedback": presentation.question_feedback(
                list(r.questions), r.customer.first_words_condition,
                result.asked_conditions, result.mistake_conditions, r.customer.conditions),
            # SPEC 18: sales, stars, the customer's reaction. Not used by grading or coaches.
            "stage": presentation.round_stage(r.seed, r.round_no, body.shade_id,
                                              result.violated_conditions, result.score["total"]),
            # SPEC 14.1 record; the browser keeps it and sends it back with the next new round.
            "record": record,
        }

    @app.delete("/api/round/{round_id}", status_code=204)
    def abandon_round(round_id: str):
        """Drop an open round without grading it (restart, SPEC 18.8). Nothing is recorded."""
        with lock:
            get_open(round_id)
            open_rounds.pop(round_id)

    @app.post("/api/restart/plan")
    def restart_plan(body: RestartBody):
        """SPEC 18.8: which finished rounds the browser keeps after a restart.

        Changes nothing: the browser asks, shows what will be removed, and only after the
        player confirms does it keep the listed rounds and drop its open round.
        """
        history = [h.model_dump() for h in body.history]
        check_rounds_in_order(history)
        return presentation.restart_plan(history, body.scope)

    def check_day_history(history):
        """Finished rounds sent for a day screen (SPEC 18.6, 18.11): in order, consistent."""
        check_rounds_in_order(history)
        shades = load_shades()
        for h in history:
            shade = shades.get(h["recommended_shade_id"])
            if shade is None or shade["price_tier"] is None:  # never on a shelf (SPEC 6.1)
                raise HTTPException(422, f"unknown shade in round {h['round']}")
            if not 0 <= h["score"]["total"] <= 100:
                raise HTTPException(422, f"score total out of range in round {h['round']}")
            if h["is_correct"] != (not h["violated_conditions"]):  # SPEC 8.3, 18.3
                raise HTTPException(422, f"is_correct and violated conditions disagree in round {h['round']}")

    @app.post("/api/day/summary")
    def day_summary(body: DaySummaryBody):
        """SPEC 18.6: a day's numbers from the browser's finished rounds (code only)."""
        history = [h.model_dump() for h in body.history]
        check_day_history(history)
        last_day = presentation.day_of(len(history) + 1)[0]
        if body.day is not None and body.day > last_day:
            raise HTTPException(422, f"day {body.day} has not started")
        return presentation.day_summary(history, body.day)

    @app.post("/api/day/journal")
    def day_journal_route(body: DayJournalBody):
        """SPEC 18.11: the manager's journal of one closed day. Not the coach.

        At most one AI call per day's facts: the answer is kept in memory and given again
        for the same facts (the browser also keeps it, so a reload does not ask again).
        """
        history = [h.model_dump() for h in body.history]
        check_day_history(history)
        try:
            facts = day_journal.day_facts(history, body.day)
        except day_journal.DayNotClosed as exc:
            raise HTTPException(422, str(exc))
        key = day_journal.render_facts(facts)
        with lock:
            day_lock = journal_locks.setdefault(key, threading.Lock())
        with day_lock:
            with lock:
                if key in journals:
                    return journals[key]
            made = day_journal.write_journal(facts, ai)
            with lock:
                journals[key] = made
                while len(journals) > MAX_JOURNALS:
                    old = next(iter(journals))
                    journals.pop(old)
                    journal_locks.pop(old, None)
            return made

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


app = create_app()
