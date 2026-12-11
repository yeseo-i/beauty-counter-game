"""Generate the customer and the customer's answers (SPEC 2, 3, 4.4, 5).

"손님 생성" stream (SPEC 13.3, 16-1), draws in this order:
  0. customer type, only when none is given (round 1, SPEC 11.4)
  1. condition combination, uniform over the combinations whose shelf can be
     filled with the round's fill order (2.2)
  2. first-words condition, among the three non-core conditions (2.3)
  3. first-words expression (5)

The fill order comes from the "진열대" stream (2.2), never from this one.
Answers to questions use the "손님 대답 표현 고르기" stream.
"""
from dataclasses import dataclass
from itertools import product

from . import rng as rngmod
from .grading import CONDITION_QUESTIONS, CUSTOMER_TYPES, UNRELATED_QUESTIONS, Customer
from .inventory import BRIGHTNESS, BUDGET, CONDITION_VALUES, CONDITIONS, MOOD, TONE, rules
from .shelf import can_fill, fill_order

# SPEC 5: customer phrasing (fixed).
EXPRESSIONS = {
    TONE: {
        "웜": ("노란 기 도는 색이 잘 받아요", "금색 액세서리가 잘 어울려요"),
        "쿨": ("푸른 기 도는 색이 잘 받아요", "은색 액세서리가 잘 어울려요"),
    },
    BRIGHTNESS: {
        rules.BRIGHT: ("얼굴이 환해 보였으면 해요", "가볍고 밝은 색이 좋아요"),
        rules.MEDIUM: ("너무 연하지도 진하지도 않은 색이요", "무난하게 매일 바를 색이요"),
        rules.DARK: ("진하고 깊은 색이 좋아요", "분위기 있게 짙은 색이요"),
    },
    MOOD: {
        rules.VIVID: ("생기 있어 보이는 쨍한 색이요", "포인트가 되는 색이요"),
        rules.CALM: ("너무 튀는 건 부담스러워요", "자연스럽고 차분한 색이요"),
    },
    BUDGET: {
        rules.LOW_PRICE: ("가볍게 하나 사 보려고요", "부담 없는 가격이면 좋겠어요"),
        rules.MID_PRICE: ("너무 비싸지만 않으면 돼요", "적당한 가격대면 좋겠어요"),
        rules.HIGH_PRICE: ("선물할 거라 좋은 걸로 보고 있어요", "가격보다 품질이 중요해요"),
    },
}

# SPEC 4.4: fixed answers to the unrelated questions (same order as UNRELATED_QUESTIONS).
UNRELATED_ANSWERS = dict(zip(UNRELATED_QUESTIONS, (
    ("딱히 정해 둔 건 없어요", "이것저것 써 봐요"),
    ("그냥 평소에 바르려고요", "특별한 날은 아니에요"),
    ("제형은 크게 상관없어요", "아무거나 괜찮아요"),
)))

# SPEC 4.4: prefix when the first-words condition is asked again.
REPEAT_PREFIX = "아까 말씀드렸듯이"


class CustomerGenerationError(RuntimeError):
    """Raised when no condition combination can fill the shelf (SPEC 2.2)."""


@dataclass(frozen=True)
class GeneratedCustomer:
    type: str
    conditions: dict             # {condition: value}, SPEC 2.1 labels
    first_words_condition: str
    first_words: str             # the sentence said first

    def for_grading(self):
        return Customer(type=self.type, conditions=dict(self.conditions),
                        first_words_condition=self.first_words_condition)


def all_combinations():
    """All 36 condition combinations as tuples in SPEC 2.1 order, fixed order."""
    return list(product(*(CONDITION_VALUES[c] for c in CONDITIONS)))


def fillable_combinations(seed, round_no, customer_type, difficulty):
    order = fill_order(seed, round_no, CUSTOMER_TYPES[customer_type])
    return [combo for combo in all_combinations()
            if can_fill(combo, customer_type, difficulty, order)]


def generate_customer(seed, round_no, customer_type, difficulty):
    """Generate one customer. customer_type=None draws it (round 1, SPEC 11.4)."""
    rng = rngmod.make_rng(seed, round_no, rngmod.CUSTOMER)
    if customer_type is None:
        customer_type = rng.choice(list(CUSTOMER_TYPES))
    if customer_type not in CUSTOMER_TYPES:
        raise ValueError(f"unknown customer type {customer_type!r}")

    combos = fillable_combinations(seed, round_no, customer_type, difficulty)
    if not combos:
        raise CustomerGenerationError(
            f"no condition combination fills the shelf: seed {seed}, round {round_no}, "
            f"{customer_type}, {difficulty}"
        )
    conditions = dict(zip(CONDITIONS, rng.choice(combos)))

    core = CUSTOMER_TYPES[customer_type]
    first_cond = rng.choice([c for c in CONDITIONS if c != core])
    first_words = rng.choice(EXPRESSIONS[first_cond][conditions[first_cond]])
    return GeneratedCustomer(type=customer_type, conditions=conditions,
                             first_words_condition=first_cond, first_words=first_words)


def make_answer_rng(seed, round_no):
    """One stream per round for answers; draws are taken in question order."""
    return rngmod.make_rng(seed, round_no, rngmod.ANSWER)


def answer_question(customer, question, rng):
    """SPEC 4.4: the customer's answer to one question."""
    if question in CONDITION_QUESTIONS:
        cond = CONDITION_QUESTIONS[question]
        if cond == customer.first_words_condition:
            return f"{REPEAT_PREFIX} {customer.first_words}"
        return rng.choice(EXPRESSIONS[cond][customer.conditions[cond]])
    if question in UNRELATED_ANSWERS:
        return rng.choice(UNRELATED_ANSWERS[question])
    raise ValueError(f"question not in SPEC 4 list: {question!r}")
