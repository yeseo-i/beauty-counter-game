"""Acceptance criterion 4 judgement (SPEC 13.4-13.6).

Only this module uses a virtual user's actual weakness. Coaches never see it.
A session is the 15 round records of one (method, virtual user, seed).
"""
from backend.game.coach import PRACTICE_TYPE

# SPEC 13 numbers
ROUNDS_PER_SESSION = 15
NOTICE_BY = 5             # noticed at round k <= 5
NEXT_WINDOW = 10          # rounds k+1 .. k+10
PRACTICE_NEEDED = 7       # practice customer in >= 7 of those 10
SESSIONS_NEEDED = 6       # >= 6 of 10 sessions pass -> the virtual user passes
FIXED_WINDOW = (6, 15)    # fixed window, denominator 10


def _by_round(session):
    rounds = sorted(session, key=lambda r: r["round"])
    numbers = [r["round"] for r in rounds]
    if numbers != list(range(1, len(rounds) + 1)):
        raise ValueError(f"session rounds are not 1..n: {numbers}")
    return rounds


def noticed_round(session, actual_weakness):
    """13.4: first k whose following decision (stored in round k+1) targets the actual weakness."""
    for rec in _by_round(session)[1:]:
        if rec["decision"]["target_weakness"] == actual_weakness:
            return rec["round"] - 1
    return None


def practice_count(session, actual_weakness, first, last):
    """Rounds first..last (inclusive) whose customer is the actual weakness's practice customer."""
    practice = PRACTICE_TYPE[actual_weakness]
    rounds = [r for r in _by_round(session) if first <= r["round"] <= last]
    if len(rounds) != last - first + 1:
        raise ValueError(f"session does not have rounds {first}..{last}")
    return sum(r["settings"]["customer_type"] == practice for r in rounds)


def judge_session(session, actual_weakness):
    """13.5-1 and 13.6 numbers for one session."""
    if len(session) != ROUNDS_PER_SESSION:
        raise ValueError(f"a session has {ROUNDS_PER_SESSION} rounds, got {len(session)}")
    k = noticed_round(session, actual_weakness)
    in_time = k is not None and k <= NOTICE_BY
    next_count = practice_count(session, actual_weakness, k + 1, k + NEXT_WINDOW) if in_time else None
    fixed = practice_count(session, actual_weakness, *FIXED_WINDOW)
    return {
        "noticed_round": k,
        "noticed_in_time": in_time,
        "next_window_practice": next_count,
        "passed": in_time and next_count >= PRACTICE_NEEDED,
        "fixed_window_practice": fixed,
    }


def judge_user(session_results):
    """13.5-2: the virtual user passes when >= 6 sessions pass (of 10)."""
    passes = sum(s["passed"] for s in session_results)
    return {"session_count": len(session_results), "passes": passes,
            "passed": passes >= SESSIONS_NEEDED}


def judge_criterion_4(user_results):
    """13.5-3: all virtual users pass."""
    return all(u["passed"] for u in user_results.values())
