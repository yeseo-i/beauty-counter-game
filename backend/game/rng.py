"""Random number generators keyed by (seed, round number, purpose) (SPEC 13.3).

Each purpose gets its own stream, so drawing from one never moves another.
The key is hashed with SHA-256 (not Python's hash(), which changes between
runs), so the same key gives the same stream in every process.
"""
import hashlib
import json
import random

# SPEC 13.3 purpose names, verbatim.
CUSTOMER = "손님 생성"
SHELF = "진열대"
VIRTUAL_USER = "가상 사용자"
ANSWER = "손님 대답 표현 고르기"
RULE_COACH_TYPE = "단순 코치가 실수가 없을 때 손님 유형 고르기"
RANDOM_METHOD = "무작위 방식의 선택"

# SPEC 18 (screen presentation only; never used by grading or a coach). New purpose
# names give new streams, so every stream above is unchanged.
CUSTOMER_LOOK = "손님 그림"
REACTION_LINE = "손님 반응 대사"

PURPOSES = (CUSTOMER, SHELF, VIRTUAL_USER, ANSWER, RULE_COACH_TYPE, RANDOM_METHOD,
            CUSTOMER_LOOK, REACTION_LINE)


class UnknownPurposeError(ValueError):
    """Raised for a purpose name that SPEC 13.3 does not list."""


def make_rng(seed, round_no, purpose):
    """Return a random.Random for (seed, round number, purpose)."""
    if purpose not in PURPOSES:
        raise UnknownPurposeError(f"purpose {purpose!r} is not in SPEC 13.3: {PURPOSES}")
    if not isinstance(seed, int) or isinstance(seed, bool):
        raise TypeError(f"seed must be int, got {seed!r}")
    if not isinstance(round_no, int) or isinstance(round_no, bool):
        raise TypeError(f"round number must be int, got {round_no!r}")
    # JSON list keeps the parts separate: (1, 12) and (11, 2) never collide.
    key = json.dumps([seed, round_no, purpose], ensure_ascii=False).encode("utf-8")
    digest = hashlib.sha256(key).digest()
    return random.Random(int.from_bytes(digest, "big"))
