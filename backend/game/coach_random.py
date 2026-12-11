"""Random method (SPEC 13.2). Uses only the "무작위 방식의 선택" stream.

Draw order: customer_type, difficulty, hint.
"""
from . import rng as rngmod
from .coach import (
    CUSTOMER_TYPE_OPTIONS,
    DIFFICULTY_OPTIONS,
    NONE,
    level_up_for,
    validate_decision,
)

REASON = "무작위"


def decide(history, seed, next_round):
    if not history:
        raise ValueError("random method needs at least one past round (round 1 is the start setting)")
    rng = rngmod.make_rng(seed, next_round, rngmod.RANDOM_METHOD)
    customer_type = rng.choice(list(CUSTOMER_TYPE_OPTIONS))
    difficulty = rng.choice(list(DIFFICULTY_OPTIONS))
    hint = rng.choice([True, False])
    previous = history[-1]["settings"]["difficulty"]
    decision = {
        "customer_type": customer_type,
        "difficulty": difficulty,
        "hint": hint,
        "level_up": level_up_for(difficulty, previous),
        "target_weakness": NONE,
        "reason": REASON,
    }
    ok, why = validate_decision(decision, previous)
    if not ok:
        raise RuntimeError(f"random method made an invalid decision: {why}")
    return decision
