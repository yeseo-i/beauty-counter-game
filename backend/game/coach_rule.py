"""Rule coach (SPEC 12). Sees only coach_view(records); see coach.py."""
from . import rng as rngmod
from .coach import (
    CUSTOMER_TYPE_OPTIONS,
    NONE,
    PRACTICE_TYPE,
    WEAKNESS_OF_CONDITION,
    level_up_for,
    step_difficulty,
    validate_decision,
)
from .grading import mistake_conditions

# SPEC 12 numbers
RECENT_MISTAKE_ROUNDS = 5
RECENT_SCORE_ROUNDS = 3
LEVEL_UP_AVERAGE = 80   # recent average >= 80 -> one step up
KEEP_AVERAGE = 50       # 50 <= average < 80 -> keep; < 50 -> one step down
HINT_BELOW = 50         # previous score < 50 -> hint
TIE_ORDER = ("budget", "brightness", "mood", "tone")  # SPEC 12.1


def mistake_counts(history):
    """{weakness: rounds with that mistake} over the last min(5, n) rounds (SPEC 9.2, 12.1)."""
    counts = {w: 0 for w in TIE_ORDER}
    for r in history[-RECENT_MISTAKE_ROUNDS:]:
        for cond in mistake_conditions(r["first_words_condition"], r["asked_conditions"],
                                       r["violated_conditions"]):
            counts[WEAKNESS_OF_CONDITION[cond]] += 1
    return counts


def pick_weakness(counts):
    """Most mistakes; ties broken by TIE_ORDER; none when there are no mistakes."""
    best = max(counts[w] for w in TIE_ORDER)
    if best == 0:
        return NONE
    return next(w for w in TIE_ORDER if counts[w] == best)


def decide(history, seed, next_round):
    """Decision for round `next_round` from the rounds before it."""
    if not history:
        raise ValueError("rule coach needs at least one past round (round 1 is the start setting)")

    counts = mistake_counts(history)
    target = pick_weakness(counts)
    if target == NONE:
        rng = rngmod.make_rng(seed, next_round, rngmod.RULE_COACH_TYPE)
        customer_type = rng.choice(list(CUSTOMER_TYPE_OPTIONS))
    else:
        customer_type = PRACTICE_TYPE[target]

    recent = history[-RECENT_SCORE_ROUNDS:]
    average = sum(r["score"]["total"] for r in recent) / len(recent)
    step = 1 if average >= LEVEL_UP_AVERAGE else 0 if average >= KEEP_AVERAGE else -1
    previous = history[-1]["settings"]["difficulty"]
    difficulty = step_difficulty(previous, step)

    last_score = history[-1]["score"]["total"]
    hint = last_score < HINT_BELOW

    count_text = ", ".join(f"{w} {counts[w]}" for w in TIE_ORDER)
    reason = (f"최근 {len(history[-RECENT_MISTAKE_ROUNDS:])}판 실수 {count_text} → {target}; "
              f"최근 {len(recent)}판 평균 {average:.1f}점 → {difficulty}; "
              f"직전 {last_score}점 → 힌트 {'있음' if hint else '없음'}")
    decision = {
        "customer_type": customer_type,
        "difficulty": difficulty,
        "hint": hint,
        "level_up": level_up_for(difficulty, previous),
        "target_weakness": target,
        "reason": reason,
    }
    ok, why = validate_decision(decision, previous)
    if not ok:
        raise RuntimeError(f"rule coach made an invalid decision: {why}")
    return decision
