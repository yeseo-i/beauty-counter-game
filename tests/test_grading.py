"""Run the grader against tests/grading_cases.json (SPEC 15) and check invalid input.

Comparison follows meta.notes of grading_cases.json:
- asked_conditions: list in the order asked (re-asks included, unrelated excluded).
- violated_conditions, mistake_conditions: compared as sets.
"""
import json
from pathlib import Path

import pytest

from backend.game.grading import Customer, GradingInputError, grade
from backend.game.inventory import load_shades

CASES_FILE = Path(__file__).resolve().parent / "grading_cases.json"
with open(CASES_FILE, encoding="utf-8") as f:
    CASES = json.load(f)["cases"]


def _customer(case):
    c = case["customer"]
    return Customer(type=c["type"], conditions=c["conditions"],
                    first_words_condition=c["first_words_condition"])


def _run(case, **override):
    args = {
        "customer": _customer(case),
        "shelf": case["shelf"],
        "questions": case["questions"],
        "recommended_shade_id": case["recommended_shade_id"],
    }
    args.update(override)
    return grade(**args)


def test_case_count():
    assert len(CASES) == 30


@pytest.mark.parametrize("case", CASES, ids=[c["case_id"] for c in CASES])
def test_grading_case(case):
    exp = case["expected"]
    got = _run(case)
    assert got.asked_conditions == exp["asked_conditions"]
    assert set(got.violated_conditions) == set(exp["violated_conditions"])
    assert got.is_correct == exp["is_correct"]
    assert got.score == exp["score"]
    assert set(got.mistake_conditions) == set(exp["mistake_conditions"])


# --- invalid input (not part of grading_cases.json) ---------------------------

BASE = next(c for c in CASES if c["case_id"] == "G01")


def test_invalid_question_not_in_list():
    with pytest.raises(GradingInputError, match="not in SPEC 4"):
        _run(BASE, questions=["좋아하는 색이 뭐예요?"])


def test_invalid_repeated_question():
    q = "생각하신 가격대가 있으세요?"
    with pytest.raises(GradingInputError, match="asked twice"):
        _run(BASE, questions=[q, q])


def test_invalid_four_questions():
    questions = [
        "평소 쿨톤, 웜톤 중 어느 쪽이 잘 받으세요?",
        "밝은 색과 진한 색 중 어떤 쪽을 좋아하세요?",
        "생기 있고 또렷한 느낌이 좋으세요, 차분한 느낌이 좋으세요?",
        "생각하신 가격대가 있으세요?",
    ]
    with pytest.raises(GradingInputError, match="at most 3"):
        _run(BASE, questions=questions)


def test_invalid_recommendation_not_on_shelf():
    off_shelf = "1047-0"  # exists in inventory, not on G01's shelf
    assert off_shelf not in BASE["shelf"]
    with pytest.raises(GradingInputError, match="not on the shelf"):
        _run(BASE, recommended_shade_id=off_shelf)


# --- invalid customer / shelf (extra checks in grading.py) --------------------

def _customer_with(**override):
    c = dict(BASE["customer"])
    c["conditions"] = dict(c["conditions"])
    c.update(override)
    return Customer(type=c["type"], conditions=c["conditions"],
                    first_words_condition=c["first_words_condition"])


def test_invalid_customer_type():
    with pytest.raises(GradingInputError, match="unknown customer type"):
        _run(BASE, customer=_customer_with(type="충동구매형"))


def test_invalid_condition_value():
    conditions = dict(BASE["customer"]["conditions"], 톤="뉴트럴")
    with pytest.raises(GradingInputError, match="value"):
        _run(BASE, customer=_customer_with(conditions=conditions))


def test_invalid_condition_missing():
    conditions = dict(BASE["customer"]["conditions"])
    del conditions["예산"]
    with pytest.raises(GradingInputError, match="exactly"):
        _run(BASE, customer=_customer_with(conditions=conditions))


def test_invalid_first_words_is_core():
    # G01 is 가격 민감형, so 예산 is the core condition (SPEC 3, 2.3).
    with pytest.raises(GradingInputError, match="core condition"):
        _run(BASE, customer=_customer_with(first_words_condition="예산"))


@pytest.mark.parametrize("size", [8, 10])
def test_invalid_shelf_size(size):
    extra = next(s for s in load_shades() if s not in BASE["shelf"]
                 and load_shades()[s]["price_tier"] is not None)
    shelf = BASE["shelf"][:8] if size == 8 else BASE["shelf"] + [extra]
    with pytest.raises(GradingInputError, match="must have 9"):
        _run(BASE, shelf=shelf)


def test_invalid_shelf_duplicate():
    shelf = BASE["shelf"][:8] + [BASE["shelf"][0]]
    with pytest.raises(GradingInputError, match="repeated"):
        _run(BASE, shelf=shelf)


def test_invalid_shelf_unknown_shade():
    shelf = BASE["shelf"][:8] + ["no-such-shade"]
    with pytest.raises(GradingInputError, match="not in data/inventory.json"):
        _run(BASE, shelf=shelf)


def test_invalid_shelf_null_price_tier():
    null_id = next(s for s, v in load_shades().items() if v["price_tier"] is None)
    # Replace one shade that is not the recommended one, so only the null check can fail.
    replaced = next(s for s in BASE["shelf"] if s != BASE["recommended_shade_id"])
    shelf = [null_id if s == replaced else s for s in BASE["shelf"]]
    with pytest.raises(GradingInputError, match="price_tier null"):
        _run(BASE, shelf=shelf)
