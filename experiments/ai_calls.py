"""AI call counts and progress of experiment runs; dry runs with the fake AI.

    # progress of a run (finished sessions, AI calls so far, last request)
    .venv/bin/python -m experiments.ai_calls progress <run id>

    # count calls in finished records (real or fake)
    .venv/bin/python -m experiments.ai_calls count experiments/runs/<run id>.jsonl

    # acceptance criterion 4 experiment and the extended experiment, fake AI only
    .venv/bin/python -m experiments.ai_calls dry-run

Counts from records cover finished sessions only. A stopped session's requests are
still in <run id>_ai_transcript.jsonl, so "HTTP requests in transcript" is what the
provider actually received. The dry run uses experiments/fake_llm.py (no network,
no key); its decisions are not an AI coach result, only its counts and sizes matter.
"""
import argparse
import json
import sys
from pathlib import Path
from statistics import mean

from backend.game.coach_ai import AICoach, LLMConfig
from backend.game.records import RUNS_DIR, read_jsonl
from experiments import extended, runner
from experiments.fake_llm import FakeLLM
from experiments.sessions import load_progress


def count_calls(records):
    traces = [r["decision"]["ai_trace"] for r in records
              if r["method"] == "ai_coach" and r["decision"]["decider"] != "start"]
    per_decision = [t["prompt_chars"] for t in traces]
    per_call = [c for t in traces for c in t["prompt_chars_calls"]]
    return {
        "decisions": len(traces),
        "ai_calls": sum(t["ai_calls"] for t in traces),
        "http_requests": sum(t["http_requests"] for t in traces),
        "tool_used": sum(t["tool_used"] for t in traces),
        "fallbacks": sum(t["fallback_reason"] is not None for t in traces),
        "prompt_chars_total": sum(per_decision),
        "prompt_chars_per_decision_max": max(per_decision, default=0),
        "prompt_chars_per_decision_mean": round(mean(per_decision), 1) if per_decision else 0,
        "prompt_chars_per_call_max": max(per_call, default=0),
        "prompt_chars_first_call_max": max((t["prompt_chars_calls"][0] for t in traces
                                            if t["prompt_chars_calls"]), default=0),
    }


def transcript_summary(path):
    path = Path(path)
    if not path.exists():
        return None
    lines = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
    statuses = {}
    for e in lines:
        key = str(e.get("status", e.get("error")))
        statuses[key] = statuses.get(key, 0) + 1
    last = lines[-1] if lines else None
    return {"http_requests": len(lines), "by_status": statuses,
            "last": None if last is None else {k: last.get(k) for k in
                                               ("transcript_id", "call", "attempt", "status",
                                                "error", "elapsed_ms")}}


def progress(run_id, runs_dir=RUNS_DIR):
    plan, done, records = load_progress(run_id, runs_dir)
    if plan is None:
        return {"run_id": run_id, "state": "없음 (meta 파일이 없다)"}
    total = len(plan["methods"]) * len(plan["players"]) * len(plan["seeds"])
    return {"run_id": run_id, "kind": plan["kind"],
            "state": "끝남" if plan.get("complete") else "진행 중 또는 멈춤",
            "sessions": f"{len(done)}/{total}",
            "finished_sessions": count_calls([r for rs in done.values() for r in rs]),
            "transcript": transcript_summary(runner.transcript_path(run_id, runs_dir))}


def dry_run(runs_dir=RUNS_DIR):
    fake = FakeLLM()
    coach = AICoach(LLMConfig("http://fake-llm.invalid/v1", "fake-model", "fake-key"),
                    transport=fake.transport, sleep=lambda s: None)
    runner.METHODS["ai_coach"] = runner.ai_method(coach)
    base = runner.run_experiment(["ai_coach"], "fake_ai_baseline", runs_dir=runs_dir, restart=True)
    ext = extended.run_extended(["ai_coach"], "fake_ai_extended", runs_dir=runs_dir, restart=True)
    return {"criterion_4": count_calls(base), "extended": count_calls(ext)}


def _print(name, c):
    print(f"{name}: " + ", ".join(f"{k}={v}" for k, v in c.items()))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("count")
    c.add_argument("files", nargs="+")
    pr = sub.add_parser("progress")
    pr.add_argument("run_ids", nargs="+")
    sub.add_parser("dry-run")
    args = ap.parse_args(argv)
    if args.cmd == "count":
        for f in args.files:
            _print(f, count_calls(read_jsonl(f)))
    elif args.cmd == "progress":
        for run_id in args.run_ids:
            print(json.dumps(progress(run_id), ensure_ascii=False, indent=1))
    else:
        for name, counts in dry_run().items():
            _print(name, counts)
    return 0


if __name__ == "__main__":
    sys.exit(main())
