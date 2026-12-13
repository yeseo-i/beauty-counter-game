"""Count AI calls in experiment records, and dry-run both experiments with the fake AI.

    # count calls in any run (real or fake)
    .venv/bin/python -m experiments.ai_calls count experiments/runs/<run id>.jsonl

    # acceptance criterion 4 experiment and the extended experiment, fake AI only
    .venv/bin/python -m experiments.ai_calls dry-run

The dry run uses experiments/fake_llm.py (no network, no key). Its decisions are not
an AI coach result; only the call counts and prompt sizes mean anything.
Records and transcripts go to experiments/runs/fake_ai_*.jsonl (gitignored).
"""
import argparse
import sys

from backend.game.coach_ai import AICoach, LLMConfig
from backend.game.records import RUNS_DIR, read_jsonl
from experiments import extended, runner
from experiments.fake_llm import FakeLLM


def count_calls(records):
    traces = [r["decision"]["ai_trace"] for r in records
              if r["method"] == "ai_coach" and r["decision"]["decider"] != "start"]
    return {
        "decisions": len(traces),
        "ai_calls": sum(t["ai_calls"] for t in traces),
        "http_requests": sum(t["http_requests"] for t in traces),
        "tool_used": sum(t["tool_used"] for t in traces),
        "fallbacks": sum(t["fallback_reason"] is not None for t in traces),
        "prompt_chars_total": sum(t["prompt_chars"] for t in traces),
        "prompt_chars_max_per_decision": max((t["prompt_chars"] for t in traces), default=0),
    }


def dry_run(runs_dir=RUNS_DIR):
    fake = FakeLLM()
    coach = AICoach(LLMConfig("http://fake-llm.invalid/v1", "fake-model", "fake-key"),
                    transport=fake.transport, sleep=lambda s: None)
    runner.METHODS["ai_coach"] = runner.ai_method(coach)
    base = runner.run_experiment(["ai_coach"], "fake_ai_baseline", runs_dir=runs_dir)
    ext = extended.run_extended(["ai_coach"], "fake_ai_extended", runs_dir=runs_dir)
    return {"criterion_4": count_calls(base), "extended": count_calls(ext)}


def _print(name, c):
    print(f"{name}: " + ", ".join(f"{k}={v}" for k, v in c.items()))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("count")
    c.add_argument("files", nargs="+")
    sub.add_parser("dry-run")
    args = ap.parse_args(argv)
    if args.cmd == "count":
        for f in args.files:
            _print(f, count_calls(read_jsonl(f)))
    else:
        for name, counts in dry_run().items():
            _print(name, counts)
    return 0


if __name__ == "__main__":
    sys.exit(main())
