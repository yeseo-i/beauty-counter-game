"""What every coach shares (SPEC 9, 11): options, the decision checker, the start
decision, and the coach's view of past rounds.

A coach (rule coach, random method, later the AI coach) is a function
    decide(history, seed, next_round) -> decision dict
where `history` is coach_view(records): play data only. It never contains the
player id, the run id, the method, or anything about which virtual user plays.
"""
from .grading import CUSTOMER_TYPES
from .inventory import BRIGHTNESS, BUDGET, MOOD, TONE
from .shelf import DIFFICULTIES, MEDIUM

# SPEC 9.1
WEAKNESS_OF_CONDITION = {BUDGET: "budget", BRIGHTNESS: "brightness", MOOD: "mood", TONE: "tone"}
NONE = "none"
WEAKNESSES = ("budget", "brightness", "mood", "tone", NONE)

# SPEC 9.3: weakness -> practice customer
PRACTICE_TYPE = {
    "budget": "가격 민감형",
    "brightness": "밝기 까다로움형",
    "mood": "분위기 중시형",
    "tone": "톤 확실형",
}

# SPEC 11.1
DECISION_KEYS = ("customer_type", "difficulty", "hint", "level_up", "target_weakness", "reason")
CUSTOMER_TYPE_OPTIONS = tuple(CUSTOMER_TYPES)
DIFFICULTY_OPTIONS = DIFFICULTIES
# SPEC 11.1 says only "짧은 설명". Decided here (not in SPEC): a non-empty string of at most
# this many characters after stripping whitespace.
MAX_REASON_LENGTH = 200

# SPEC 11.4
START_DIFFICULTY = MEDIUM
START_REASON = "시작 설정"

# Decision makers (SPEC 14.1)
DECIDER_START, DECIDER_AI, DECIDER_RULE, DECIDER_FALLBACK, DECIDER_RANDOM = (
    "start", "ai", "rule", "fallback", "random")


def level_up_for(difficulty, previous_difficulty):
    """SPEC 11.2: true only when difficulty is exactly one step above the previous round."""
    if previous_difficulty is None:
        return False
    return DIFFICULTIES.index(difficulty) == DIFFICULTIES.index(previous_difficulty) + 1


def step_difficulty(previous_difficulty, step):
    """Move -1/0/+1 steps, staying at the ends (SPEC 11.2)."""
    i = DIFFICULTIES.index(previous_difficulty) + step
    return DIFFICULTIES[max(0, min(len(DIFFICULTIES) - 1, i))]


def type_matches_target(customer_type, target_weakness):
    """SPEC 14.1: None when target is none, else whether the type is the practice customer."""
    if target_weakness == NONE:
        return None
    return customer_type == PRACTICE_TYPE[target_weakness]


def validate_decision(decision, previous_difficulty):
    """SPEC 11.3 check. Returns (valid, reasons); reasons is empty when valid.

    Invalid when any value is outside the options (11.1, including target_weakness
    and the reason format) or level_up disagrees with difficulty (11.2).
    A customer_type that is not the target's practice customer is allowed.
    """
    reasons = []
    if not isinstance(decision, dict):
        return False, [f"decision is not an object: {type(decision).__name__}"]
    missing = [k for k in DECISION_KEYS if k not in decision]
    extra = [k for k in decision if k not in DECISION_KEYS]
    if missing:
        reasons.append(f"missing keys: {missing}")
    if extra:
        reasons.append(f"unknown keys: {extra}")

    def check(key, ok, why):
        if key in decision and not ok(decision[key]):
            reasons.append(f"{key}={decision[key]!r}: {why}")

    check("customer_type", lambda v: isinstance(v, str) and v in CUSTOMER_TYPE_OPTIONS,
          f"not in {CUSTOMER_TYPE_OPTIONS}")
    check("difficulty", lambda v: isinstance(v, str) and v in DIFFICULTY_OPTIONS,
          f"not in {DIFFICULTY_OPTIONS}")
    check("hint", lambda v: isinstance(v, bool), "not true/false")
    check("level_up", lambda v: isinstance(v, bool), "not true/false")
    check("target_weakness", lambda v: isinstance(v, str) and v in WEAKNESSES,
          f"not in {WEAKNESSES}")
    check("reason", lambda v: isinstance(v, str) and 0 < len(v.strip()) <= MAX_REASON_LENGTH,
          f"not a non-empty string of at most {MAX_REASON_LENGTH} characters")

    if (not reasons and previous_difficulty is not None
            and decision["level_up"] != level_up_for(decision["difficulty"], previous_difficulty)):
        reasons.append(
            f"level_up={decision['level_up']} does not match difficulty "
            f"{previous_difficulty} -> {decision['difficulty']} (SPEC 11.2)"
        )
    return not reasons, reasons


# Fields of a round record that a coach may see (SPEC 14.1 play data only).
COACH_VIEW_FIELDS = ("round", "settings", "first_words_condition", "questions",
                     "asked_conditions", "recommended_shade_id", "is_correct",
                     "violated_conditions", "score")
SETTINGS_FIELDS = ("customer_type", "difficulty", "hint", "level_up")


def coach_view(records):
    """Past rounds as a coach sees them, oldest first.

    Left out on purpose: run id, method, player id, seed, the decision block
    (target_weakness, reason), the customer's hidden conditions and the shelf.
    """
    view = []
    for r in sorted(records, key=lambda r: r["round"]):
        view.append({
            "round": r["round"],
            "settings": {k: r["settings"][k] for k in SETTINGS_FIELDS},
            "first_words_condition": r["customer"]["first_words_condition"],
            "questions": list(r["questions"]),
            "asked_conditions": list(r["asked_conditions"]),
            "recommended_shade_id": r["recommended_shade_id"],
            "is_correct": r["is_correct"],
            "violated_conditions": list(r["violated_conditions"]),
            "score": dict(r["score"]),
        })
    return view
