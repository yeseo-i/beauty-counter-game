"""Virtual users A, B, C (SPEC 10). Fixed before the AI coach is built.

A virtual user never sees the customer's hidden conditions. It gets only what
a player gets:
  - the first words (a sentence),
  - ask(question) -> the customer's answer (a sentence),
  - the shelf: shade ids and their store labels (SPEC 6.6).
Sentences are read back into condition values with the SPEC 5 table reversed.

Draws use the "가상 사용자" stream only (SPEC 13.3), in this order:
  1. order of the condition questions (shuffle)
  2. the recommended shade among the candidates
Hints are never used (SPEC 10.1).
"""
from dataclasses import dataclass

from . import rng as rngmod
from .customer import EXPRESSIONS, REPEAT_PREFIX
from .grading import CONDITION_QUESTIONS
from .inventory import BRIGHTNESS, BUDGET, CONDITIONS, MOOD
from .shelf import STORE_LABELS, store_labels

QUESTION_FOR = {cond: q for q, cond in CONDITION_QUESTIONS.items()}


def _reverse_expressions():
    table = {}
    for cond, by_value in EXPRESSIONS.items():
        for value, phrases in by_value.items():
            for phrase in phrases:
                if phrase in table:
                    raise ValueError(f"SPEC 5 phrase used twice: {phrase!r}")
                table[phrase] = (cond, value)
    return table


PHRASE_TO_CONDITION = _reverse_expressions()
LABEL_TO_VALUE = {cond: {label: value for value, label in labels.items()}
                  for cond, labels in STORE_LABELS.items()}


class VirtualUserError(RuntimeError):
    """Raised when a virtual user cannot read a sentence or finds no candidate."""


def interpret(sentence):
    """A customer sentence -> (condition, value), using SPEC 5 reversed (4.4 prefix allowed)."""
    prefix = f"{REPEAT_PREFIX} "
    phrase = sentence[len(prefix):] if sentence.startswith(prefix) else sentence
    if phrase not in PHRASE_TO_CONDITION:
        raise VirtualUserError(f"cannot read customer sentence: {sentence!r}")
    return PHRASE_TO_CONDITION[phrase]


def shelf_values(shade_id):
    """What a player reads off a card: the four store labels, as condition values."""
    labels = store_labels(shade_id)
    return {c: LABEL_TO_VALUE[c][labels[c]] for c in CONDITIONS}


@dataclass(frozen=True)
class VirtualUser:
    name: str
    description: str
    weakness: str                  # SPEC 9.1 name of the mistake this user repeats
    never_ask: frozenset           # conditions this user never asks about
    ignored_in_recommendation: frozenset  # conditions this user does not use when choosing

    def play(self, view, shelf_ids, seed, round_no):
        """Ask, then recommend. `view` offers only .first_words and .ask(question).

        Returns (questions asked, recommended shade id).
        """
        rng = rngmod.make_rng(seed, round_no, rngmod.VIRTUAL_USER)

        known = {}
        cond, value = interpret(view.first_words)
        known[cond] = value

        # 10.1/10.2: ask each condition not heard in the first words, except never_ask.
        to_ask = [c for c in CONDITIONS if c not in known and c not in self.never_ask]
        rng.shuffle(to_ask)
        questions = []
        for cond in to_ask:
            question = QUESTION_FOR[cond]
            questions.append(question)
            got_cond, got_value = interpret(view.ask(question))
            if got_cond != cond:
                raise VirtualUserError(f"asked {cond}, answer was about {got_cond}")
            known[cond] = got_value

        use = {c: v for c, v in known.items() if c not in self.ignored_in_recommendation}
        candidates = [sid for sid in shelf_ids
                      if all(shelf_values(sid)[c] == v for c, v in use.items())]
        if not candidates:
            raise VirtualUserError(f"{self.name}: no shade on the shelf matches {use}")
        return questions, rng.choice(candidates)


# SPEC 10.2 (A, B, C) and 17.3 (P, used only by the extended experiment)
VIRTUAL_USERS = {
    "A": VirtualUser("A", "예산을 묻지 않음", "budget",
                     never_ask=frozenset({BUDGET}), ignored_in_recommendation=frozenset()),
    "B": VirtualUser("B", "밝기 조건을 어김", "brightness",
                     never_ask=frozenset(), ignored_in_recommendation=frozenset({BRIGHTNESS})),
    "C": VirtualUser("C", "분위기를 무시함", "mood",
                     never_ask=frozenset({MOOD}), ignored_in_recommendation=frozenset({MOOD})),
    "P": VirtualUser("P", "완벽", "none",
                     never_ask=frozenset(), ignored_in_recommendation=frozenset()),
}
