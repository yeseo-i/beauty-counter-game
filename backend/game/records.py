"""Round records (SPEC 14). One round = one JSON line.

Real games append to records/plays.jsonl; experiments write
experiments/runs/<run id>.jsonl. Both paths are gitignored.
"""
import json
from pathlib import Path

from .coach import type_matches_target

ROOT = Path(__file__).resolve().parents[2]
PLAYS_FILE = ROOT / "records" / "plays.jsonl"
RUNS_DIR = ROOT / "experiments" / "runs"

METHODS = ("ai_coach", "rule_coach", "random")  # SPEC 14.1


def build_record(*, run_id, method, round_result, player_id, decision, decider,
                 hint, ai_original=None, invalid_reasons=None, ai_trace=None):
    """SPEC 14.1 record for one round.

    `decision` is the decision that set this round (made after the previous round).
    `round_result` is a backend.game.round.RoundResult.
    """
    if method not in METHODS:
        raise ValueError(f"unknown method {method!r}")
    r = round_result
    return {
        "run_id": run_id,
        "method": method,
        "round": r.round_no,
        "player_id": player_id,
        "seed": r.seed,
        "settings": {
            "customer_type": r.customer.type,
            "difficulty": r.difficulty,
            "hint": hint,
            "level_up": decision["level_up"],
        },
        "decision": {
            "decider": decider,
            "target_weakness": decision["target_weakness"],
            "reason": decision["reason"],
            "type_matches_target": (None if decider == "start"
                                    else type_matches_target(r.customer.type,
                                                             decision["target_weakness"])),
            "ai_original": ai_original,          # only for decider "fallback"
            "invalid_reasons": invalid_reasons,  # only for decider "fallback"
            "ai_trace": ai_trace,                # only for the AI coach (SPEC 11.5)
        },
        "customer": {
            "conditions": dict(r.customer.conditions),
            "first_words_condition": r.customer.first_words_condition,
            "first_words": r.customer.first_words,
        },
        "shelf": list(r.shelf.shade_ids),
        "questions": list(r.questions),
        "asked_conditions": list(r.grade.asked_conditions),
        "recommended_shade_id": r.recommended_shade_id,
        "is_correct": r.grade.is_correct,
        "violated_conditions": list(r.grade.violated_conditions),
        "score": dict(r.grade.score),
    }


def write_jsonl(path, records):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for rec in records:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def append_jsonl(path, record):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def read_jsonl(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def append_play(record, path=PLAYS_FILE):
    """Append one real-game round to records/plays.jsonl."""
    append_jsonl(path, record)
