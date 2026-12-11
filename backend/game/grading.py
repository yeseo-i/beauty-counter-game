"""Grade one play (SPEC v1.2, chapters 4, 8, 9).

Input: customer (type, four conditions, first-words condition), the nine
shelf shade ids, the questions asked (SPEC 4 sentences, in order), and the
recommended shade id.

Output: asked conditions, violated conditions, correctness, score breakdown
(recommendation / questions / total), and the conditions counted as mistakes.

Invalid input raises GradingInputError; nothing is skipped silently.
"""
from dataclasses import dataclass

from .inventory import (
    BRIGHTNESS,
    BUDGET,
    CONDITION_VALUES,
    CONDITIONS,
    MOOD,
    TONE,
    load_shades,
    shade_conditions,
)

# SPEC 3: customer type -> core condition.
CUSTOMER_TYPES = {
    "가격 민감형": BUDGET,
    "톤 확실형": TONE,
    "밝기 까다로움형": BRIGHTNESS,
    "분위기 중시형": MOOD,
}

# SPEC 4.1: condition questions (fixed sentences).
CONDITION_QUESTIONS = {
    "평소 쿨톤, 웜톤 중 어느 쪽이 잘 받으세요?": TONE,
    "밝은 색과 진한 색 중 어떤 쪽을 좋아하세요?": BRIGHTNESS,
    "생기 있고 또렷한 느낌이 좋으세요, 차분한 느낌이 좋으세요?": MOOD,
    "생각하신 가격대가 있으세요?": BUDGET,
}

# SPEC 4.2: unrelated questions (fixed sentences).
UNRELATED_QUESTIONS = (
    "주로 어떤 브랜드 쓰세요?",
    "어디 가실 때 바르실 거예요?",
    "촉촉한 제형을 좋아하세요?",
)

# SPEC 1: at most 3 questions. SPEC 6: nine shades on the shelf.
MAX_QUESTIONS = 3
SHELF_SIZE = 9

# SPEC 8.1: recommendation score by number of violated conditions.
SCORE_ALL_MATCH = 60
SCORE_ONE_WRONG = 20
SCORE_TWO_OR_MORE_WRONG = 0

# SPEC 8.2: question score.
SCORE_CORE_QUESTION = 20
SCORE_OTHER_QUESTION = 10


class GradingInputError(ValueError):
    """Raised when the play to grade breaks SPEC rules."""


@dataclass(frozen=True)
class Customer:
    type: str
    conditions: dict  # {condition name: value}, SPEC 2.1 labels
    first_words_condition: str


@dataclass(frozen=True)
class GradeResult:
    asked_conditions: list    # in the order asked, re-asks included
    violated_conditions: list  # SPEC 2.1 order
    is_correct: bool
    score: dict               # {"recommendation", "questions", "total"}
    mistake_conditions: list  # SPEC 2.1 order


def _ordered(conds):
    return [c for c in CONDITIONS if c in conds]


def _validate_customer(customer):
    if customer.type not in CUSTOMER_TYPES:
        raise GradingInputError(f"unknown customer type {customer.type!r}")
    if set(customer.conditions) != set(CONDITIONS):
        raise GradingInputError(
            f"customer conditions must be exactly {CONDITIONS}, got {sorted(customer.conditions)}"
        )
    for cond, value in customer.conditions.items():
        if value not in CONDITION_VALUES[cond]:
            raise GradingInputError(f"customer {cond} value {value!r} not in {CONDITION_VALUES[cond]}")
    if customer.first_words_condition not in CONDITIONS:
        raise GradingInputError(f"unknown first-words condition {customer.first_words_condition!r}")
    if customer.first_words_condition == CUSTOMER_TYPES[customer.type]:
        # SPEC 2.3 / 3: the core condition is never revealed in the first words.
        raise GradingInputError(
            f"first-words condition {customer.first_words_condition!r} is the core condition of {customer.type!r}"
        )


def _validate_shelf(shelf, shades):
    if len(shelf) != SHELF_SIZE:
        raise GradingInputError(f"shelf must have {SHELF_SIZE} shades, got {len(shelf)}")
    if len(set(shelf)) != len(shelf):
        raise GradingInputError("shelf has a repeated shade id")
    for sid in shelf:
        if sid not in shades:
            raise GradingInputError(f"shelf shade {sid!r} is not in data/inventory.json")
        if shades[sid]["price_tier"] is None:
            raise GradingInputError(f"shelf shade {sid!r} has price_tier null (SPEC 6.1)")


def _validate_questions(questions):
    if len(questions) > MAX_QUESTIONS:
        raise GradingInputError(f"at most {MAX_QUESTIONS} questions, got {len(questions)}")
    seen = set()
    for q in questions:
        if q not in CONDITION_QUESTIONS and q not in UNRELATED_QUESTIONS:
            raise GradingInputError(f"question not in SPEC 4 list: {q!r}")
        if q in seen:
            raise GradingInputError(f"question asked twice: {q!r}")
        seen.add(q)


def mistake_conditions(first_words_condition, asked_conditions, violated_conditions):
    """SPEC 9.2: a condition is a mistake if violated, or not in the first words and not asked.

    Counted once per condition per play. Returned in SPEC 2.1 order.
    """
    not_asked_hidden = {c for c in CONDITIONS
                        if c != first_words_condition and c not in asked_conditions}
    return _ordered(set(violated_conditions) | not_asked_hidden)


def grade(customer, shelf, questions, recommended_shade_id):
    """Grade one play. See module docstring."""
    shades = load_shades()
    _validate_customer(customer)
    _validate_shelf(shelf, shades)
    _validate_questions(questions)
    if recommended_shade_id not in shelf:
        raise GradingInputError(f"recommended shade {recommended_shade_id!r} is not on the shelf")

    core = CUSTOMER_TYPES[customer.type]
    revealed = customer.first_words_condition

    # Asked conditions, in order; unrelated questions are not listed.
    asked = [CONDITION_QUESTIONS[q] for q in questions if q in CONDITION_QUESTIONS]

    # SPEC 8.2: only conditions hidden by the first words earn points.
    question_score = 0
    for cond in asked:
        if cond == revealed:
            continue
        question_score += SCORE_CORE_QUESTION if cond == core else SCORE_OTHER_QUESTION

    # SPEC 8.1: compare the recommended shade with the customer's conditions.
    rec = shade_conditions(shades[recommended_shade_id])
    violated = _ordered({c for c in CONDITIONS if rec[c] != customer.conditions[c]})
    if not violated:
        rec_score = SCORE_ALL_MATCH
    elif len(violated) == 1:
        rec_score = SCORE_ONE_WRONG
    else:
        rec_score = SCORE_TWO_OR_MORE_WRONG

    mistakes = mistake_conditions(revealed, asked, violated)

    return GradeResult(
        asked_conditions=asked,
        violated_conditions=violated,
        is_correct=not violated,
        score={
            "recommendation": rec_score,
            "questions": question_score,
            "total": rec_score + question_score,
        },
        mistake_conditions=mistakes,
    )
