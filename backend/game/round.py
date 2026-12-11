"""Play one round without a coach: customer -> questions and answers -> recommendation -> grade.

The customer type and difficulty are given directly. No hint is shown, since
virtual users do not use hints (SPEC 10.1).
"""
from dataclasses import dataclass

from .customer import answer_question, generate_customer, make_answer_rng
from .grading import grade
from .shelf import build_shelf
from .virtual_users import VIRTUAL_USERS


class CustomerView:
    """What the player can hear: the first words and answers to questions.

    The customer object is kept only inside the ask closure, so the hidden
    conditions are not reachable through any attribute of the view.
    """

    __slots__ = ("first_words", "_ask", "questions", "answers")

    def __init__(self, customer, answer_rng):
        self.first_words = customer.first_words
        self._ask = lambda question: answer_question(customer, question, answer_rng)
        self.questions = []
        self.answers = []

    def ask(self, question):
        answer = self._ask(question)
        self.questions.append(question)
        self.answers.append(answer)
        return answer


@dataclass(frozen=True)
class RoundResult:
    user: str
    seed: int
    round_no: int
    difficulty: str
    customer: object   # GeneratedCustomer
    shelf: object      # Shelf
    questions: list
    answers: list
    recommended_shade_id: str
    grade: object      # GradeResult


def play_round(user, seed, round_no, customer_type, difficulty):
    """Play one round with virtual user `user` ("A", "B" or "C")."""
    if user not in VIRTUAL_USERS:
        raise ValueError(f"unknown virtual user {user!r}")
    customer = generate_customer(seed, round_no, customer_type, difficulty)
    shelf = build_shelf(seed, round_no, customer.type, customer.conditions, difficulty)
    view = CustomerView(customer, make_answer_rng(seed, round_no))
    questions, recommended = VIRTUAL_USERS[user].play(view, shelf.shade_ids, seed, round_no)
    if questions != view.questions:
        raise RuntimeError("virtual user's question list differs from what the customer heard")
    result = grade(customer.for_grading(), list(shelf.shade_ids), view.questions, recommended)
    return RoundResult(user=user, seed=seed, round_no=round_no, difficulty=difficulty,
                       customer=customer, shelf=shelf, questions=list(view.questions),
                       answers=list(view.answers), recommended_shade_id=recommended,
                       grade=result)
