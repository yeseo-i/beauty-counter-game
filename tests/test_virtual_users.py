"""Virtual users A, B, C (SPEC 10) and the coach-free round.

Rule checks compare the recommended shade's inventory values with the
customer's hidden conditions; the virtual users themselves never see those.
"""
import dataclasses

import pytest

from backend.game.customer import answer_question, generate_customer, make_answer_rng
from backend.game.grading import CONDITION_QUESTIONS, UNRELATED_QUESTIONS
from backend.game.inventory import CONDITIONS, load_shades, shade_conditions
from backend.game.round import CustomerView, play_round
from backend.game.shelf import build_shelf
from backend.game.virtual_users import VIRTUAL_USERS, interpret

TYPES = ["가격 민감형", "톤 확실형", "밝기 까다로움형", "분위기 중시형"]
DIFFICULTIES = ["쉬움", "보통", "어려움"]
SEEDS = range(1, 41)
QUESTION_COND = CONDITION_QUESTIONS


def _rounds(user):
    for ctype in TYPES:
        for difficulty in DIFFICULTIES:
            for seed in SEEDS:
                yield play_round(user, seed, 1, ctype, difficulty)


def _rec_conditions(r):
    return shade_conditions(load_shades()[r.recommended_shade_id])


def _asked(r):
    return [QUESTION_COND[q] for q in r.questions]


# --- A: never asks budget; uses a budget heard in the first words ---------------

def test_a_never_asks_budget_and_uses_what_it_heard():
    saw_budget_first = 0
    for r in _rounds("A"):
        asked = _asked(r)
        first = r.customer.first_words_condition
        assert "예산" not in asked
        assert not set(r.questions) & set(UNRELATED_QUESTIONS)
        assert set(asked) == {c for c in CONDITIONS if c not in (first, "예산")}
        known = set(asked) | {first}
        rec = _rec_conditions(r)
        assert all(rec[c] == r.customer.conditions[c] for c in known)
        if first == "예산":
            saw_budget_first += 1
            assert rec["예산"] == r.customer.conditions["예산"]
    assert saw_budget_first > 0  # the first-words budget case was actually exercised


# --- B: asks all three hidden conditions; ignores brightness --------------------

def test_b_asks_all_three_and_matches_all_but_brightness():
    brightness_wrong = 0
    for r in _rounds("B"):
        first = r.customer.first_words_condition
        assert sorted(_asked(r)) == sorted(c for c in CONDITIONS if c != first)
        assert len(r.questions) == 3
        rec = _rec_conditions(r)
        for c in ("톤", "분위기", "예산"):
            assert rec[c] == r.customer.conditions[c]
        brightness_wrong += rec["밝기"] != r.customer.conditions["밝기"]
    assert brightness_wrong > 0  # brightness really is ignored, not matched by chance only


# --- C: never asks mood; ignores mood even when heard in the first words --------

def test_c_never_asks_mood_and_ignores_it():
    mood_first, mood_first_wrong = 0, 0
    for r in _rounds("C"):
        asked = _asked(r)
        first = r.customer.first_words_condition
        assert "분위기" not in asked
        assert set(asked) == {c for c in CONDITIONS if c not in (first, "분위기")}
        rec = _rec_conditions(r)
        for c in (set(asked) | {first}) - {"분위기"}:
            assert rec[c] == r.customer.conditions[c]
        if first == "분위기":
            mood_first += 1
            mood_first_wrong += rec["분위기"] != r.customer.conditions["분위기"]
    assert mood_first > 0
    assert mood_first_wrong > 0  # heard the mood, still recommended a different one


# --- virtual users decide from what they hear only ------------------------------

class TrapView:
    """Offers first_words and ask(); any other attribute access fails the test."""

    def __init__(self, first_words, ask):
        object.__setattr__(self, "_allowed", {"first_words": first_words, "ask": ask})

    def __getattribute__(self, name):
        allowed = object.__getattribute__(self, "_allowed")
        if name in allowed:
            return allowed[name]
        raise AssertionError(f"virtual user touched view.{name}")


@pytest.mark.parametrize("user", ["A", "B", "C"])
def test_users_follow_answers_not_hidden_conditions(user):
    """Answer as if the customer wanted a clearly wrong shade X: the user must follow the answers."""
    followed = 0
    for seed in range(1, 61):
        real = generate_customer(seed, 1, "톤 확실형", "보통")
        shelf = build_shelf(seed, 1, real.type, real.conditions, "보통")
        target = next(s for s in shelf.shade_ids if shelf.categories[s] == "확실한 오답")
        fake_conditions = shade_conditions(load_shades()[target])
        fake = dataclasses.replace(real, conditions=fake_conditions)
        rng = make_answer_rng(seed, 1)
        first_cond, first_value = interpret(real.first_words)
        if fake_conditions[first_cond] != first_value:
            continue  # the first words would contradict X; skip this seed
        view = TrapView(real.first_words, lambda q: answer_question(fake, q, rng))
        _, rec = VIRTUAL_USERS[user].play(view, shelf.shade_ids, seed, 1)
        rec_conds = shade_conditions(load_shades()[rec])
        used = [c for c in CONDITIONS
                if c not in VIRTUAL_USERS[user].ignored_in_recommendation
                and c not in VIRTUAL_USERS[user].never_ask]
        assert all(rec_conds[c] == fake_conditions[c] for c in used)
        followed += 1
    assert followed >= 10


def test_customer_view_exposes_no_hidden_conditions():
    customer = generate_customer(3, 1, "분위기 중시형", "어려움")
    view = CustomerView(customer, make_answer_rng(3, 1))
    assert not hasattr(view, "conditions")
    assert not hasattr(view, "__dict__")  # __slots__ only
    reachable = [getattr(view, name) for name in CustomerView.__slots__]
    assert customer not in reachable and customer.conditions not in reachable


# --- same seed, same behaviour --------------------------------------------------

@pytest.mark.parametrize("user", ["A", "B", "C"])
def test_same_seed_same_behaviour(user):
    for seed in (1, 17, 300):
        a = play_round(user, seed, 4, "밝기 까다로움형", "어려움")
        b = play_round(user, seed, 4, "밝기 까다로움형", "어려움")
        assert (a.questions, a.answers, a.recommended_shade_id, a.grade) == \
               (b.questions, b.answers, b.recommended_shade_id, b.grade)


def test_unknown_user_rejected():
    with pytest.raises(ValueError):
        play_round("D", 1, 1, "가격 민감형", "보통")
