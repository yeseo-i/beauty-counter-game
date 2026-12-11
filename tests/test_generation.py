"""Customer and shelf generation (SPEC 2, 3, 4.4, 5, 6, 13.3; acceptance criterion 2).

Shelf categories are recomputed here from data/inventory.json and the
customer's conditions, not taken from Shelf.categories.
"""
import json
import os
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

from backend.game import rng as rngmod
from backend.game import shelf as shelf_mod
from backend.game.customer import (
    EXPRESSIONS,
    CustomerGenerationError,
    REPEAT_PREFIX,
    UNRELATED_ANSWERS,
    answer_question,
    fillable_combinations,
    generate_customer,
    make_answer_rng,
)
from backend.game.grading import CONDITION_QUESTIONS, CUSTOMER_TYPES, UNRELATED_QUESTIONS, grade
from backend.game.inventory import CONDITIONS, load_shades, shade_conditions
from backend.game.shelf import ShelfError, _feasible, build_shelf

ROOT = Path(__file__).resolve().parents[1]
SEEDS = range(1, 201)
TYPES = ["가격 민감형", "톤 확실형", "밝기 까다로움형", "분위기 중시형"]
DIFFICULTIES = ["쉬움", "보통", "어려움"]

# SPEC 6.3, written out again here on purpose (the test must not read the code's table).
EXPECTED = {
    # difficulty: (correct, confusing differing only in core, sorted non-core counts, clearly wrong)
    "쉬움": (3, 0, [0, 0, 0], 6),
    "보통": (2, 2, [0, 1, 1], 3),
    "어려움": (1, 4, [1, 1, 2], 0),
}
CORE = {"가격 민감형": "예산", "톤 확실형": "톤", "밝기 까다로움형": "밝기", "분위기 중시형": "분위기"}


def _diffs(shade_id, conditions):
    conds = shade_conditions(load_shades()[shade_id])
    return [c for c in CONDITIONS if conds[c] != conditions[c]]


def _round(seed, ctype, difficulty, round_no=1):
    customer = generate_customer(seed, round_no, ctype, difficulty)
    shelf = build_shelf(seed, round_no, ctype, customer.conditions, difficulty)
    return customer, shelf


def _check_round(seed, ctype, difficulty):
    """Return a list of problems for one generated round (empty = pass)."""
    problems = []
    customer, shelf = _round(seed, ctype, difficulty)
    core = CORE[ctype]
    ids = list(shelf.shade_ids)
    shades = load_shades()

    if customer.type != ctype:
        problems.append(f"type {customer.type}")
    if customer.first_words_condition == core:
        problems.append("first words reveal the core condition")
    if customer.first_words not in EXPRESSIONS[customer.first_words_condition][
            customer.conditions[customer.first_words_condition]]:
        problems.append(f"first words {customer.first_words!r} not a SPEC 5 phrase for the condition")
    if len(ids) != 9:
        problems.append(f"{len(ids)} shades")
    if len(set(ids)) != len(ids):
        problems.append("repeated shade")
    per_product = Counter(shades[s]["product_id"] for s in ids)
    if max(per_product.values()) > 2:
        problems.append(f"product limit broken: {per_product.most_common(1)}")
    if any(shades[s]["price_tier"] is None for s in ids):
        problems.append("price_tier null on shelf")

    diffs = {s: _diffs(s, customer.conditions) for s in ids}
    correct = [s for s, d in diffs.items() if not d]
    clear = [s for s, d in diffs.items() if len(d) >= 2]
    by_cond = Counter(d[0] for d in diffs.values() if len(d) == 1)
    non_core = sorted(by_cond.get(c, 0) for c in CONDITIONS if c != core)
    got = (len(correct), by_cond.get(core, 0), non_core, len(clear))
    if len(correct) < 1:
        problems.append("no correct shade")
    if got != EXPECTED[difficulty]:
        problems.append(f"composition {got} != {EXPECTED[difficulty]}")

    # The step 1 grader must agree with the generated shelf.
    gc = customer.for_grading()
    for s, d in diffs.items():
        result = grade(gc, ids, [], s)
        if not d and not result.is_correct:
            problems.append(f"grader: correct {s} graded wrong")
        if len(d) == 1 and len(result.violated_conditions) != 1:
            problems.append(f"grader: confusing {s} violated {result.violated_conditions}")
    return problems


# --- acceptance criterion 2: 200 seeds x 4 types x 3 difficulties = 2,400 ------

# ASCII ids, because pytest escapes Korean in test ids.
TYPE_IDS = ["budget", "tone", "brightness", "mood"]
DIFFICULTY_IDS = ["easy", "medium", "hard"]


@pytest.mark.parametrize("difficulty", DIFFICULTIES, ids=DIFFICULTY_IDS)
@pytest.mark.parametrize("ctype", TYPES, ids=TYPE_IDS)
def test_acceptance_2(ctype, difficulty):
    failures, passed = {}, 0
    for seed in SEEDS:
        problems = _check_round(seed, ctype, difficulty)
        if problems:
            failures[seed] = problems
        else:
            passed += 1
    assert passed + len(failures) == len(SEEDS)
    assert not failures, f"{len(failures)}/{len(SEEDS)} failed: {dict(list(failures.items())[:5])}"


# --- determinism ---------------------------------------------------------------

def _snapshot(cases):
    out = []
    for seed, round_no, ctype, difficulty in cases:
        customer, shelf = _round(seed, ctype, difficulty, round_no)
        out.append({
            "conditions": customer.conditions,
            "first_words_condition": customer.first_words_condition,
            "first_words": customer.first_words,
            "shelf": list(shelf.shade_ids),
        })
    return out


SNAPSHOT_CASES = [(1, 1, "가격 민감형", "보통"), (7, 3, "톤 확실형", "어려움"),
                  (42, 15, "분위기 중시형", "쉬움"), (200, 2, "밝기 까다로움형", "어려움")]


def test_same_input_same_output():
    assert _snapshot(SNAPSHOT_CASES) == _snapshot(SNAPSHOT_CASES)


@pytest.mark.parametrize("hashseed", ["0", "12345"])
def test_same_output_in_new_process(hashseed):
    code = (
        "import json, sys; sys.path.insert(0, '.');"
        "from tests.test_generation import _snapshot, SNAPSHOT_CASES;"
        "print(json.dumps(_snapshot(SNAPSHOT_CASES), ensure_ascii=False))"
    )
    env = dict(os.environ, PYTHONHASHSEED=hashseed)  # differs from this process on purpose
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env,
                         capture_output=True, text=True, check=True).stdout
    assert json.loads(out) == _snapshot(SNAPSHOT_CASES)


def test_different_round_or_seed_changes_stream():
    a = rngmod.make_rng(1, 12, rngmod.SHELF).random()
    b = rngmod.make_rng(11, 2, rngmod.SHELF).random()
    c = rngmod.make_rng(1, 12, rngmod.CUSTOMER).random()
    assert len({a, b, c}) == 3


# --- streams do not affect each other ------------------------------------------

def test_answer_draws_do_not_change_customer_or_shelf():
    seed, round_no, ctype, difficulty = 5, 4, "분위기 중시형", "어려움"
    before = _round(seed, ctype, difficulty, round_no)
    answer_rng = make_answer_rng(seed, round_no)
    for _ in range(50):
        for q in list(CONDITION_QUESTIONS) + list(UNRELATED_ANSWERS):
            answer_question(before[0], q, answer_rng)
    user_rng = rngmod.make_rng(seed, round_no, rngmod.VIRTUAL_USER)
    for _ in range(100):
        user_rng.random()
    assert _round(seed, ctype, difficulty, round_no) == before


def test_customer_and_shelf_streams_are_separate():
    # Drawing from the customer stream does not move the shelf stream, and vice versa.
    shelf_first = rngmod.make_rng(3, 1, rngmod.SHELF).random()
    cust = rngmod.make_rng(3, 1, rngmod.CUSTOMER)
    for _ in range(100):
        cust.random()
    assert rngmod.make_rng(3, 1, rngmod.SHELF).random() == shelf_first


def test_unknown_purpose_rejected():
    with pytest.raises(rngmod.UnknownPurposeError):
        rngmod.make_rng(1, 1, "셰이드 고르기")


# --- customer answers (SPEC 4.4) -----------------------------------------------

def test_answers_follow_spec():
    customer, _ = _round(9, "가격 민감형", "보통")
    answer_rng = make_answer_rng(9, 1)
    for q, cond in CONDITION_QUESTIONS.items():
        ans = answer_question(customer, q, answer_rng)
        if cond == customer.first_words_condition:
            assert ans == f"{REPEAT_PREFIX} {customer.first_words}"
        else:
            assert ans in EXPRESSIONS[cond][customer.conditions[cond]]
    for q, options in UNRELATED_ANSWERS.items():
        assert answer_question(customer, q, answer_rng) in options
    with pytest.raises(ValueError):
        answer_question(customer, "좋아하는 색이 뭐예요?", answer_rng)


def test_round_one_type_is_drawn_from_customer_stream():
    picks = {generate_customer(seed, 1, None, "보통").type for seed in range(1, 41)}
    assert picks <= set(CUSTOMER_TYPES)
    assert len(picks) > 1
    assert generate_customer(8, 1, None, "보통") == generate_customer(8, 1, None, "보통")


# --- fillability test itself (the real inventory fills every combination) -------

def test_feasible_respects_product_limit():
    # Three correct shades needed, but they all come from one product: max 2 allowed.
    assert not _feasible({"정답": 3}, {101: {"정답": 3}}, {101: 2})
    assert _feasible({"정답": 3}, {101: {"정답": 2}, 102: {"정답": 1}}, {101: 2, 102: 2})
    # Two categories competing for one product's two slots.
    assert not _feasible({"정답": 2, "확실한 오답": 1},
                         {101: {"정답": 2, "확실한 오답": 5}}, {101: 2})


# --- SPEC text: phrasing (5) and unrelated answers (4.4) read from SPEC.md ------

SPEC_TEXT = (ROOT / "docs" / "SPEC.md").read_text(encoding="utf-8")


def _section(start, end):
    i = SPEC_TEXT.index(start)
    return SPEC_TEXT[i:SPEC_TEXT.index(end, i)]


def test_expressions_match_spec_5():
    rows = re.findall(r'^\| (\S+) \| (\S+) \| "([^"]+)" \| "([^"]+)" \|$',
                      _section("## 5.", "## 6."), re.M)
    assert len(rows) == 10  # 20 phrases
    spec = {(cond, value): (e1, e2) for cond, value, e1, e2 in rows}
    code = {(cond, value): pair for cond, by_value in EXPRESSIONS.items()
            for value, pair in by_value.items()}
    assert code == spec


def test_unrelated_answers_match_spec_4_4():
    topic_to_question = dict(re.findall(r'^\| (\S+) \| "([^"]+)" \|$',
                                        _section("### 4.2", "### 4.3"), re.M))
    rows = re.findall(r'^\| (\S+) \| "([^"]+)" \| "([^"]+)" \|$',
                      _section("### 4.4", "## 5."), re.M)
    assert len(topic_to_question) == 3 and len(rows) == 3  # 6 answers
    spec = {topic_to_question[topic]: (a1, a2) for topic, a1, a2 in rows}
    assert set(spec) == set(UNRELATED_QUESTIONS)
    assert UNRELATED_ANSWERS == spec


# --- combination filtering and errors with a reduced, fake inventory -----------
# The real data/inventory.json is not touched: shelf.load_shades is replaced
# for the test and the caches are cleared before and after.

TONE_CODE = {"웜": "warm", "쿨": "cool"}

# Easy shelf = 3 correct + 6 clearly wrong (SPEC 6.3). All three tuples differ
# from each other in 2 or more conditions, so each is "clearly wrong" for the others.
COMBO_A = ("웜", "밝음", "선명", "저가")
COMBO_A2 = ("쿨", "어두움", "차분", "고가")
COMBO_B = ("웜", "어두움", "차분", "중가")  # 3 shades, all from one product


def _fake_shades(groups):
    """groups: [(combo, product_id, number of shades)] -> {shade_id: shade}"""
    out = {}
    for combo, pid, n in groups:
        for i in range(n):
            sid = f"fake{pid}-{i}"
            out[sid] = {"shade_id": sid, "product_id": pid, "tone": TONE_CODE[combo[0]],
                        "brightness": combo[1], "mood": combo[2], "price_tier": combo[3]}
    return out


# A: products 1, 2 (2 shades each). A2: products 6, 7 (2 each). B: product 3 (3 shades).
# A  -> 3 correct from 4 (ok), 6 wrong from A2 (4) + B (max 2 by product limit) = 6: fillable
# A2 -> same as A: fillable
# B  -> 3 correct but only 2 allowed from product 3: NOT fillable
# any other combo -> no correct shade: NOT fillable
PARTLY_FILLABLE = [(COMBO_A, 1, 2), (COMBO_A, 2, 2), (COMBO_A2, 6, 2), (COMBO_A2, 7, 2),
                   (COMBO_B, 3, 3)]
# Only B: no combination can be filled.
NONE_FILLABLE = [(COMBO_B, 3, 3), (COMBO_B, 4, 1)]


@pytest.fixture
def fake_inventory(monkeypatch):
    def install(groups):
        data = _fake_shades(groups)
        monkeypatch.setattr(shelf_mod, "load_shades", lambda: data)
        shelf_mod._priced_shades.cache_clear()
        shelf_mod.can_fill.cache_clear()
    yield install
    shelf_mod._priced_shades.cache_clear()
    shelf_mod.can_fill.cache_clear()


def test_unfillable_combinations_are_never_drawn(fake_inventory):
    fake_inventory(PARTLY_FILLABLE)
    drawn = Counter()
    for ctype in TYPES:
        assert set(fillable_combinations(1, 1, ctype, "쉬움")) == {COMBO_A, COMBO_A2}
        for seed in range(1, 101):
            customer = generate_customer(seed, 1, ctype, "쉬움")
            combo = tuple(customer.conditions[c] for c in CONDITIONS)
            drawn[combo] += 1
            shelf = build_shelf(seed, 1, ctype, customer.conditions, "쉬움")
            assert len(shelf.shade_ids) == 9
    assert set(drawn) == {COMBO_A, COMBO_A2}  # both drawn, nothing else
    assert sum(drawn.values()) == 400
    # The product limit is what makes B unfillable: building it must fail, not cut corners.
    with pytest.raises(ShelfError):
        build_shelf(1, 1, "톤 확실형", dict(zip(CONDITIONS, COMBO_B)), "쉬움")


def test_no_fillable_combination_raises(fake_inventory):
    fake_inventory(NONE_FILLABLE)
    for ctype in TYPES:
        for difficulty in DIFFICULTIES:
            assert fillable_combinations(1, 1, ctype, difficulty) == []
            with pytest.raises(CustomerGenerationError):
                generate_customer(1, 1, ctype, difficulty)


def test_real_inventory_restored_after_fake():
    # Runs after the fake tests in file order: the real data must be back.
    assert len(fillable_combinations(1, 1, "가격 민감형", "어려움")) == 36
    assert "fake1-0" not in shelf_mod.load_shades()
