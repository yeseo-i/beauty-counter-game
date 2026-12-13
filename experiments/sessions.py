"""Run an experiment session by session, so a stopped run can resume (SPEC 11.5).

Files in runs_dir:
    <run id>.jsonl        round records, written one finished session at a time
    <run id>.meta.json    what the run is (kind, methods, players, seeds, rounds) and
                          whether it finished

Running the same command again resumes: sessions already in <run id>.jsonl are kept
and not run again (no AI call for them); the rest run in the same order as a run
from the start, so the finished file is the same either way. A session that was
stopped is run again from round 1; its partial rounds are never written.

A <run id>.jsonl without a meta file (an older run) is replaced, as before.
"""
import json
import os
import sys
from pathlib import Path


class ExperimentStopped(Exception):
    """The AI service was unavailable (SPEC 11.5); finished sessions are saved."""


class RunMismatch(ValueError):
    """The run id already holds a different experiment."""


def paths(runs_dir, run_id):
    runs_dir = Path(runs_dir)
    return runs_dir / f"{run_id}.jsonl", runs_dir / f"{run_id}.meta.json"


def session_key(record):
    return (record["method"], record["player_id"], record["seed"])


def _read_lines(path):
    """Records of a file; a broken last line (a crash while writing) is dropped."""
    out = []
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    for i, line in enumerate(lines):
        if not line.strip():
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            if i == len(lines) - 1:
                break
            raise
    return out


def finished_sessions(records, rounds):
    """{key: records} for sessions with exactly rounds 1..rounds, in file order."""
    groups = {}
    for r in records:
        groups.setdefault(session_key(r), []).append(r)
    return {k: rs for k, rs in groups.items()
            if [r["round"] for r in rs] == list(range(1, rounds + 1))}


def _write_session(path, records):
    text = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records)
    with open(path, "a", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())


def _write_meta(meta_file, plan, complete):
    meta_file.write_text(json.dumps(dict(plan, complete=complete), ensure_ascii=False, indent=1),
                         encoding="utf-8")


def _progress(message):
    print(message, file=sys.stderr, flush=True)


def run_sessions(run_id, runs_dir, plan, tasks, restart=False, on_start=None, progress=_progress):
    """Run every task not finished yet. Returns all records in task order.

    plan: dict that identifies the run (must match the meta file to resume).
    tasks: list of ((method, player, seed), thunk() -> session records).
    on_start(fresh): called before any session runs (e.g. to open the AI transcript).
    Raises ExperimentStopped (from a thunk) after saving every finished session.
    """
    runs_file, meta_file = paths(runs_dir, run_id)
    runs_file.parent.mkdir(parents=True, exist_ok=True)
    rounds = plan["rounds"]

    done = {}
    fresh = True
    if not restart and meta_file.exists():
        old = json.loads(meta_file.read_text(encoding="utf-8"))
        old.pop("complete", None)
        if old != plan:
            raise RunMismatch(
                f"run id {run_id!r} already holds another experiment ({meta_file}). "
                "Use another --run-id, or --restart to start it over.")
        fresh = False
        if runs_file.exists():
            records = _read_lines(runs_file)
            done = finished_sessions(records, rounds)
            unknown = set(done) - {key for key, _ in tasks}
            if unknown:
                raise RunMismatch(f"{runs_file} has sessions outside this run: {sorted(unknown)}")
            kept = [r for rs in done.values() for r in rs]
            if len(kept) != len(records):   # drop a session cut off mid-write
                runs_file.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in kept),
                                     encoding="utf-8")
    if fresh:
        runs_file.write_text("", encoding="utf-8")
        _write_meta(meta_file, plan, complete=False)
    if on_start is not None:
        on_start(fresh)

    total = len(tasks)
    if done:
        progress(f"[{run_id}] 이어서 실행: 끝난 회차 {len(done)}/{total}개는 건너뜀")
    for i, (key, thunk) in enumerate(tasks, start=1):
        if key in done:
            continue
        method, player, seed = key
        try:
            records = thunk()
        except ExperimentStopped as exc:
            progress(f"[{run_id}] 멈춤 ({i}/{total}회차, {method} {player} 시드 {seed}): {exc}. "
                     f"끝난 회차 {len(done)}/{total}개는 저장됨. 같은 명령으로 다시 실행하면 이어서 진행.")
            raise
        _write_session(runs_file, records)
        done[key] = records
        progress(f"[{run_id}] {len(done)}/{total} 끝: {method} {player} 시드 {seed}")
    _write_meta(meta_file, plan, complete=True)
    return [r for key, _ in tasks for r in done[key]]


def load_progress(run_id, runs_dir):
    """For `experiments.ai_calls progress`: (plan or None, finished sessions, records)."""
    runs_file, meta_file = paths(runs_dir, run_id)
    plan = json.loads(meta_file.read_text(encoding="utf-8")) if meta_file.exists() else None
    records = _read_lines(runs_file) if runs_file.exists() else []
    rounds = plan["rounds"] if plan else None
    done = finished_sessions(records, rounds) if rounds else {}
    return plan, done, records
