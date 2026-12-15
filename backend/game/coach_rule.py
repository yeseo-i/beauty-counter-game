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


# Words for the player-facing reason (SPEC 12.4). Display only: the decision is made above.
CONDITION_NAME = {w: c for c, w in WEAKNESS_OF_CONDITION.items()}  # "budget" -> "예산"
PRACTICE_CUSTOMER_WORDS = {
    "budget": "가격에 민감한 손님",
    "brightness": "밝기에 까다로운 손님",
    "mood": "분위기를 중시하는 손님",
    "tone": "자기 톤을 확실히 아는 손님",
}


def _points(x):
    return f"{x:g}점" if x == int(x) else f"{x:.1f}점"


def reason_text(mistake_rounds, counts, target, score_rounds, average, previous, difficulty,
                step, last_score, hint):
    """SPEC 12.4: the reason as plain Korean sentences, from the numbers decide() used.

    It explains the decision; it never changes it.
    """
    if target == NONE:
        where = "지난 판에서" if mistake_rounds == 1 else f"최근 {mistake_rounds}판 동안"
        first = f"{where} 놓친 조건이 없어요. 이번 손님 유형은 무작위로 골랐어요."
    else:
        if mistake_rounds == 1:
            where = "지난 판에서"
        elif counts[target] == mistake_rounds:
            where = f"최근 {mistake_rounds}판 모두"
        else:
            where = f"최근 {mistake_rounds}판 중 {counts[target]}판에서"
        first = (f"{where} {CONDITION_NAME[target]} 조건을 놓쳤어요. "
                 f"이번엔 {PRACTICE_CUSTOMER_WORDS[target]}을 보낼게요.")

    score = (f"지난 판 점수가 {_points(average)}" if score_rounds == 1
             else f"최근 {score_rounds}판 평균이 {_points(average)}")
    if step > 0:
        second = (f"{score}으로 높아서 난이도를 {difficulty}으로 올렸어요." if difficulty != previous
                  else f"{score}으로 높지만 이미 가장 어려운 난이도라 그대로 두었어요.")
    elif step < 0:
        second = (f"{score}으로 낮아서 난이도를 {difficulty}으로 낮췄어요." if difficulty != previous
                  else f"{score}으로 낮지만 이미 가장 쉬운 난이도라 그대로 두었어요.")
    else:
        second = f"{score}이라 난이도는 {difficulty} 그대로예요."

    parts = [first, second]
    if hint:
        # With one past round the score sentence above is already about that round.
        parts.append("힌트도 켰어요." if score_rounds == 1
                     else f"지난 판이 {last_score}점으로 {HINT_BELOW}점에 못 미쳐서 힌트를 켰어요.")
    return " ".join(parts)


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

    reason = reason_text(len(history[-RECENT_MISTAKE_ROUNDS:]), counts, target,
                         len(recent), average, previous, difficulty, step, last_score, hint)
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
