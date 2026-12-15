"""Screen presentation numbers and sentences (SPEC 18).

Virtual sales, satisfaction stars, the customer's reaction line, the customer's
picture and the end-of-day summary. All of it is computed here, in the backend; the
screen only shows it.

Nothing in this module is used by grading or by any coach. It reads finished-round
records and the inventory; it never changes them.

The customer's picture depends only on (seed, round number), drawn from its own
random stream ("손님 그림"), so it says nothing about the customer type.
"""
from collections import Counter

from . import rng as rngmod
from .grading import CONDITION_QUESTIONS, UNRELATED_QUESTIONS, mistake_conditions
from .inventory import BUDGET, CONDITIONS, load_shades, rules
from .shelf import store_labels

# SPEC 18.1: one day = ten customers.
CUSTOMERS_PER_DAY = 10

# SPEC 18.2: virtual sales units per price tier, for a correct recommendation only.
SALES_UNITS = {rules.LOW_PRICE: 1, rules.MID_PRICE: 2, rules.HIGH_PRICE: 3}

# SPEC 18.3: satisfaction stars by the recommendation result (not the total alone), so
# a wrong lipstick never earns two stars through question points.
MAX_STARS = 3
PERFECT_TOTAL = 100

# SPEC 18.4: the customer's mood and fixed reaction lines per star band.
MOODS = {3: "delighted", 2: "pleased", 1: "unsure", 0: "disappointed"}
REACTION_LINES = {
    3: ("딱 찾던 색이에요. 이걸로 할게요!",
        "꼼꼼하게 물어봐 주셔서 고마워요.",
        "얼른 발라 보고 싶어요."),
    2: ("마음에 들어요. 이걸로 할게요.",
        "생각보다 잘 어울리네요.",
        "고마워요, 이거 주세요."),
    1: ("음… 거의 비슷한데 뭔가 하나가 아쉬워요.",
        "찾던 느낌이랑 조금 달라요. 좀 더 볼게요."),
    0: ("제가 원한 색이 아니에요.",
        "이건 저한테 안 맞을 것 같아요.",
        "다음에 다시 올게요."),
}

# SPEC 18.5: picture parts (file names in frontend/public/assets/kenney/modular-characters).
LOOK_PARTS = {
    "skin": ("tint1", "tint2", "tint3", "tint4", "tint5", "tint6", "tint7", "tint8"),
    "hair_color": ("black", "brown1", "brown2", "blonde", "red", "grey"),
    "hair_style": ("Woman1", "Woman2", "Woman3", "Woman4", "Woman5", "Woman6", "Man2", "Man5"),
    "eyes": ("Black", "Brown", "Pine"),
    "shirt": ("blue", "green", "grey", "navy", "pine", "red", "white"),
}


def stars_for(violated_conditions, total):
    """SPEC 18.3, from the grading result:
    correct and 100 points -> 3, correct below 100 -> 2,
    exactly one condition wrong -> 1, two or more wrong -> 0.
    """
    if not isinstance(total, int) or isinstance(total, bool) or not 0 <= total <= 100:
        raise ValueError(f"round total must be an int in 0..100, got {total!r}")
    wrong = len(violated_conditions)
    if wrong == 0:
        return 3 if total == PERFECT_TOTAL else 2
    return 1 if wrong == 1 else 0


def sales_for(shade_id, is_correct):
    """SPEC 18.2: price-tier units of the recommended shade if correct, else 0."""
    if shade_id not in load_shades():
        raise ValueError(f"unknown shade {shade_id!r}")
    if not is_correct:
        return 0
    return SALES_UNITS[store_labels(shade_id)[BUDGET]]


def day_of(round_no):
    """SPEC 18.1: (day, customer number within the day), both from 1."""
    if not isinstance(round_no, int) or isinstance(round_no, bool) or round_no < 1:
        raise ValueError(f"round number must be an int >= 1, got {round_no!r}")
    return (round_no - 1) // CUSTOMERS_PER_DAY + 1, (round_no - 1) % CUSTOMERS_PER_DAY + 1


def day_position(round_no):
    day, customer_no = day_of(round_no)
    return {"day": day, "customer_no": customer_no, "customers_per_day": CUSTOMERS_PER_DAY}


def customer_look(seed, round_no):
    """SPEC 18.5: the customer's picture, from (seed, round number) only."""
    r = rngmod.make_rng(seed, round_no, rngmod.CUSTOMER_LOOK)
    return {part: r.choice(options) for part, options in LOOK_PARTS.items()}


def reaction(seed, round_no, stars):
    """SPEC 18.4: mood and one fixed line for the stars (18.3), the line drawn by seed."""
    if stars not in REACTION_LINES:
        raise ValueError(f"stars must be 0..{MAX_STARS}, got {stars!r}")
    line = rngmod.make_rng(seed, round_no, rngmod.REACTION_LINE).choice(REACTION_LINES[stars])
    return {"mood": MOODS[stars], "line": line}


def round_stage(seed, round_no, shade_id, violated_conditions, total):
    """Everything the result screen shows besides grading (SPEC 18)."""
    day, customer_no = day_of(round_no)
    stars = stars_for(violated_conditions, total)
    return {
        **day_position(round_no),
        "closes_day": customer_no == CUSTOMERS_PER_DAY,
        "stars": stars,
        "max_stars": MAX_STARS,
        "sales_units": sales_for(shade_id, not violated_conditions),
        "reaction": reaction(seed, round_no, stars),
    }


def _fallback_reason(decision):
    if decision.get("decider") != "fallback":
        return None
    trace = decision.get("ai_trace") or {}
    return trace.get("fallback_reason") if isinstance(trace, dict) else None


def day_summary(records, day=None):
    """SPEC 18.6: one day's numbers from finished-round records (code only, no AI).

    records: finished rounds (SPEC 14.1 records), rounds 1..n. day: default the day of
    the last record (day 1 if there is none).
    """
    by_round = sorted(records, key=lambda r: r["round"])
    last_round = by_round[-1]["round"] if by_round else 0
    if day is None:
        day = day_of(last_round)[0] if last_round else 1
    rows = []
    for r in by_round:
        if day_of(r["round"])[0] != day:
            continue
        total = r["score"]["total"]
        decision = r["decision"]
        rows.append({
            "round": r["round"],
            "customer_no": day_of(r["round"])[1],
            "total": total,
            "stars": stars_for(r["violated_conditions"], total),
            "sales_units": sales_for(r["recommended_shade_id"], r["is_correct"]),
            "is_correct": r["is_correct"],
            "mistake_conditions": mistake_conditions(r["customer"]["first_words_condition"],
                                                     r["asked_conditions"],
                                                     r["violated_conditions"]),
            "customer_type": r["settings"]["customer_type"],
            "difficulty": r["settings"]["difficulty"],
            "decided_by": decision["decider"],
            "target_weakness": decision["target_weakness"],
            "reason": decision["reason"],
            "fallback_reason": _fallback_reason(decision),
        })
    counts = Counter(c for row in rows for c in row["mistake_conditions"])
    # Most first; ties in SPEC 2.1 condition order.
    frequent = sorted((c for c in CONDITIONS if counts[c]),
                      key=lambda c: (-counts[c], CONDITIONS.index(c)))
    n = len(rows)
    following_day, following_no = day_of(last_round + 1)
    return {
        "day": day,
        "customers_per_day": CUSTOMERS_PER_DAY,
        "customers_done": n,
        "closed": n == CUSTOMERS_PER_DAY,
        "sales_units": sum(row["sales_units"] for row in rows),
        "stars_total": sum(row["stars"] for row in rows),
        "max_stars": MAX_STARS,
        # Average stars per customer served today, two decimals; None before the first.
        "satisfaction_avg": round(sum(row["stars"] for row in rows) / n, 2) if n else None,
        "score_avg": round(sum(row["total"] for row in rows) / n, 1) if n else None,
        "correct_count": sum(row["is_correct"] for row in rows),
        "frequent_mistakes": [{"condition": c, "count": counts[c]} for c in frequent],
        "rounds": rows,
        # Where the next round falls (it continues the round numbers across days).
        "following_round": {"round": last_round + 1, "day": following_day,
                            "customer_no": following_no},
    }


# --- SPEC 18.7 question feedback ----------------------------------------------------

FEEDBACK_FOUND = "found"          # asked a condition hidden by the first words
FEEDBACK_REPEAT = "repeat"        # asked the condition the first words already told
FEEDBACK_UNRELATED = "unrelated"  # a question about no condition (SPEC 4.2)
FEEDBACK_MISSED = "missed"        # a hidden condition never asked

FEEDBACK_TEXT = {
    FEEDBACK_FOUND: "손님 조건을 알아냈어요",
    FEEDBACK_REPEAT: "첫마디에서 이미 들은 조건이에요",
    FEEDBACK_UNRELATED: "손님 조건과 상관없는 질문이었어요",
}


# SPEC 18.7: short names of the unrelated questions (4.2), same order as UNRELATED_QUESTIONS.
UNRELATED_TOPICS = dict(zip(UNRELATED_QUESTIONS, ("브랜드 질문", "장소 질문", "제형 질문")))


def _object_particle(word):
    """을 after a final consonant, else 를 (Hangul syllables only)."""
    last = word[-1]
    if "가" <= last <= "힣":
        return "을" if (ord(last) - ord("가")) % 28 else "를"
    return "을(를)"


def missed_text(condition):
    return f"{condition}{_object_particle(condition)} 묻지 않았어요"


def question_feedback(questions, first_words_condition, asked_conditions, mistake_conditions,
                      conditions=None):
    """SPEC 18.7: one line per question asked (in order), then one per hidden condition
    that was not asked. Built from the grading result: `asked_conditions` lists the
    condition of every condition question in order (unrelated questions are not in it),
    and the missed conditions are the mistakes (SPEC 9.2) that were neither told in the
    first words nor asked.

    Each line also carries `topic` (the condition name, or the unrelated question's short
    name) and `value`: what the player learned, the customer's value of that condition
    (`conditions`, the round's customer) for found/repeat lines, else None.
    """
    conditions = conditions or {}
    asked = iter(asked_conditions)
    items = []
    for q in questions:
        if q in CONDITION_QUESTIONS:
            cond = next(asked, None)
            if cond is None:
                raise ValueError("asked_conditions do not match the questions")
            kind = FEEDBACK_REPEAT if cond == first_words_condition else FEEDBACK_FOUND
        else:
            cond, kind = None, FEEDBACK_UNRELATED
        items.append({"question": q, "kind": kind, "condition": cond, "text": FEEDBACK_TEXT[kind],
                      "topic": cond if cond is not None else UNRELATED_TOPICS[q],
                      "value": conditions.get(cond) if cond is not None else None})
    if next(asked, None) is not None:
        raise ValueError("asked_conditions do not match the questions")
    for cond in mistake_conditions:
        if cond != first_words_condition and cond not in asked_conditions:
            items.append({"question": None, "kind": FEEDBACK_MISSED, "condition": cond,
                          "text": missed_text(cond), "topic": cond, "value": None})
    return items


# --- SPEC 18.8 day-based saving and restarting ---------------------------------------

RESTART_DAY = "day"
RESTART_ALL = "all"


def restart_plan(records, scope):
    """SPEC 18.8: which finished rounds stay after a restart. Changes nothing itself.

    A day with all ten customers finished is confirmed and is never removed by
    "오늘 다시하기"; only the rounds of the current (unfinished) day are removed.
    "처음부터 다시하기" removes everything.
    """
    by_round = sorted(records, key=lambda r: r["round"])
    if scope == RESTART_ALL:
        kept, removed = [], by_round
    elif scope == RESTART_DAY:
        current_day = day_of(len(by_round) + 1)[0]
        kept = [r for r in by_round if day_of(r["round"])[0] < current_day]
        removed = [r for r in by_round if day_of(r["round"])[0] >= current_day]
    else:
        raise ValueError(f"unknown restart scope {scope!r}")
    confirmed_days = len(kept) // CUSTOMERS_PER_DAY
    following_day, following_no = day_of(len(kept) + 1)
    return {
        "scope": scope,
        "kept_rounds": [r["round"] for r in kept],
        "removed_rounds": [r["round"] for r in removed],
        "confirmed_days": confirmed_days,
        "restart_day": following_day,
        "following_round": {"round": len(kept) + 1, "day": following_day,
                            "customer_no": following_no},
    }
