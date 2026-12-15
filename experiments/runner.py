"""Comparison experiment (SPEC 13): virtual users x methods x seeds, 15 rounds each.

Round 1 uses the start setting (11.4). From round 2 the method decides from the
coach view of the rounds so far (backend.game.coach.coach_view): play data only.

Methods are chosen by name from METHODS. "ai_coach" is the AI coach (SPEC 11.5),
built from LLM_* settings (environment or .env) the first time it is used. Its
answers outside the options (and broken JSON) fall back to the rule coach and are
counted (11.3). A 503 or timeout is retried after 30 s, 2 min and 5 min. If the
AI service is still unavailable (429 after retries, timeout, ...) the experiment stops; finished sessions are saved and the same command resumes
(experiments/sessions.py). AI requests and responses go to
experiments/runs/<run id>_ai_transcript.jsonl.

    .venv/bin/python -m experiments.runner --methods rule_coach random \
        --run-id baseline_rule_random --summary experiments/results/baseline_rule_random.md
"""
import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from statistics import mean

from backend.game import coach_ai, coach_random, coach_rule
from backend.game.coach import (
    DECIDER_AI,
    DECIDER_FALLBACK,
    DECIDER_RANDOM,
    DECIDER_RULE,
    DECIDER_START,
    NONE,
    START_DIFFICULTY,
    START_REASON,
    coach_view,
    validate_decision,
)
from backend.game.records import RUNS_DIR, build_record
from backend.game.round import play_round
from backend.game.virtual_users import VIRTUAL_USERS
from experiments import judge
from experiments.sessions import ExperimentStopped, RunMismatch, run_sessions

ROUNDS = judge.ROUNDS_PER_SESSION
SEEDS = tuple(range(1, 11))   # SPEC 13.1
USERS = ("A", "B", "C")


@dataclass(frozen=True)
class Method:
    decide: object          # decide(history, seed, next_round) -> decision dict (or coach_ai.AIAnswer)
    decider: str            # SPEC 14.1 decider name for its own valid decisions
    fallback_to_rule: bool  # True for the AI coach (11.3); others must never be invalid
    on_run_start: object = None  # on_run_start(run_id, runs_dir, fresh), once per experiment run
    stop_on_unavailable: bool = False  # AI coach: stop the experiment when the service is unavailable


class LazyAICoach:
    """The AI coach for experiments, made from LLM_* settings on first use."""

    def __init__(self, factory=None):
        """factory() -> AICoach. Default: from LLM_* settings, waiting and retrying on
        503 or timeout (coach_ai.EXPERIMENT_UNAVAILABLE_WAITS) before the run stops."""
        if factory is None:
            factory = lambda: coach_ai.AICoach.from_env(
                unavailable_waits=coach_ai.EXPERIMENT_UNAVAILABLE_WAITS)
        self._factory = factory
        self._coach = None

    @property
    def coach(self):
        if self._coach is None:
            self._coach = self._factory()
        return self._coach

    def decide(self, history, seed, next_round):
        return self.coach.decide(history, seed, next_round)

    def start_run(self, run_id, runs_dir, fresh):
        self.coach.set_transcript(transcript_path(run_id, runs_dir), append=not fresh)


def transcript_path(run_id, runs_dir):
    return Path(runs_dir) / f"{run_id}_ai_transcript.jsonl"


def ai_method(coach, stop_on_unavailable=True):
    """Method for an AI coach object (AICoach or LazyAICoach).

    Answers outside the options fall back to the rule coach. With stop_on_unavailable
    (the default for experiments) an unavailable AI service stops the experiment.
    """
    start = getattr(coach, "start_run", None) or (
        lambda run_id, runs_dir, fresh: coach.set_transcript(transcript_path(run_id, runs_dir),
                                                             append=not fresh))
    return Method(coach.decide, DECIDER_AI, fallback_to_rule=True, on_run_start=start,
                  stop_on_unavailable=stop_on_unavailable)


METHODS = {
    "rule_coach": Method(coach_rule.decide, DECIDER_RULE, fallback_to_rule=False),
    "random": Method(coach_random.decide, DECIDER_RANDOM, fallback_to_rule=False),
    "ai_coach": ai_method(LazyAICoach()),
}


def start_runs(methods, run_id, runs_dir, fresh=True):
    for m in methods:
        hook = METHODS[m].on_run_start
        if hook is not None:
            hook(run_id, runs_dir, fresh)


def register_method(name, method):
    if name in METHODS:
        raise ValueError(f"method {name!r} already registered")
    METHODS[name] = method


def player_id(user):
    return f"virtual_user_{user}"


def _jsonable(value):
    try:
        json.dumps(value)
        return value
    except (TypeError, ValueError):
        return repr(value)


def run_session(method_name, user, seed, run_id):
    """15 round records for one (method, virtual user, seed) (SPEC 13)."""
    return run_custom_session(method_name, seed, run_id, rounds=ROUNDS,
                              start_difficulty=START_DIFFICULTY,
                              user_for_round=lambda round_no, records: user,
                              player=player_id(user))


def run_custom_session(method_name, seed, run_id, *, rounds, start_difficulty,
                       user_for_round, player):
    """Round records for one session.

    user_for_round(round_no, records so far) -> "A"/"B"/"C"/"P": which virtual
    user acts in that round (SPEC 17 scenarios). Only the runner calls it; the
    coach sees coach_view(records) and nothing else.
    """
    method = METHODS[method_name]
    records = []

    first = play_round(user_for_round(1, records), seed, 1, None, start_difficulty)  # type drawn (11.4)
    start = {"customer_type": first.customer.type, "difficulty": start_difficulty,
             "hint": False, "level_up": False, "target_weakness": NONE, "reason": START_REASON}
    records.append(build_record(run_id=run_id, method=method_name, round_result=first,
                                player_id=player, decision=start,
                                decider=DECIDER_START, hint=False))

    for round_no in range(2, rounds + 1):
        history = coach_view(records)
        raw = method.decide(history, seed, round_no)
        trace = None
        if isinstance(raw, coach_ai.AIAnswer):
            raw, trace = raw.decision, raw.trace
            if method.stop_on_unavailable and trace["error_kind"] in coach_ai.STOP_KINDS:
                raise ExperimentStopped(f"{round_no}판 결정에서 {trace['error']}")
        previous = records[-1]["settings"]["difficulty"]
        ok, why = validate_decision(raw, previous)
        if trace is not None and trace["error"]:
            ok, why = False, [trace["error"]]
        ai_original = invalid = None
        if ok:
            decision, decider = raw, method.decider
        elif method.fallback_to_rule:
            decision, decider = coach_rule.decide(history, seed, round_no), DECIDER_FALLBACK
            ai_original, invalid = _jsonable(raw), why
        else:
            raise RuntimeError(f"{method_name} made an invalid decision in round {round_no}: {why}")
        if trace is not None:
            trace = coach_ai.finish_trace(trace, ok, why)

        user = user_for_round(round_no, records)
        result = play_round(user, seed, round_no, decision["customer_type"], decision["difficulty"])
        records.append(build_record(run_id=run_id, method=method_name, round_result=result,
                                    player_id=player, decision=decision,
                                    decider=decider, hint=decision["hint"],
                                    ai_original=ai_original, invalid_reasons=invalid,
                                    ai_trace=trace))
    return records


def run_experiment(methods, run_id, users=USERS, seeds=SEEDS, runs_dir=RUNS_DIR, restart=False):
    """Run every (method, user, seed) session; write runs_dir/<run_id>.jsonl; return records.

    Resumes a stopped run with the same id (finished sessions are not run again);
    restart=True starts it over. Raises ExperimentStopped if the AI service is unavailable.
    """
    for m in methods:
        if m not in METHODS:
            raise ValueError(f"unknown method {m!r}; known: {sorted(METHODS)}")
    plan = {"kind": "criterion_4", "methods": list(methods),
            "players": [player_id(u) for u in users], "seeds": list(seeds), "rounds": ROUNDS}
    tasks = [((m, player_id(u), seed),
              lambda m=m, u=u, seed=seed: run_session(m, u, seed, run_id))
             for m in methods for u in users for seed in seeds]
    return run_sessions(run_id, runs_dir, plan, tasks, restart=restart,
                        on_start=lambda fresh: start_runs(methods, run_id, runs_dir, fresh))


def summarize(records):
    """{method: {"users": {user: {...}}, "criterion_4": bool, "type_mismatch": int}}"""
    out = {}
    methods = list(dict.fromkeys(r["method"] for r in records))
    for m in methods:
        users = {}
        for user in USERS:
            pid = player_id(user)
            mine = [r for r in records if r["method"] == m and r["player_id"] == pid]
            if not mine:
                continue
            actual = VIRTUAL_USERS[user].weakness
            seeds = sorted({r["seed"] for r in mine})
            sessions = {s: judge.judge_session([r for r in mine if r["seed"] == s], actual)
                        for s in seeds}
            users[user] = {"actual_weakness": actual, "sessions": sessions,
                           **judge.judge_user(list(sessions.values()))}
        mismatches = sum(r["decision"]["type_matches_target"] is False
                         for r in records if r["method"] == m)
        out[m] = {"users": users, "criterion_4": judge.judge_criterion_4(users),
                  "type_mismatch": mismatches}
    return out


def _fmt(x, digits=1):
    return "–" if x is None else f"{x:.{digits}f}"


def _pct(ratio):
    return "–" if ratio is None else f"{100 * ratio:.1f}%"


def summary_markdown(summary, run_id, runs_file):
    lines = [f"# 비교 실험 결과: {', '.join(summary)}", "",
             f"- 실행 id: `{run_id}`",
             f"- 기록: `{runs_file}` (gitignore 대상)",
             f"- 가상 사용자 {len(USERS)}종 × 방식 {len(summary)}개 × 시드 {SEEDS[0]}~{SEEDS[-1]}, 회차당 {ROUNDS}판",
             "- 판정 기준(SPEC 13.5): 5판 이내에 알아채고 그다음 10판 중 연습 손님 7판 이상이면 회차 통과, "
             "10회 중 6회 이상 통과하면 가상 사용자 통과.",
             "- 숫자는 실행 결과 그대로다.", "",
             "## 요약", "",
             "| 방식 | 가상 사용자 (실제 약점) | 알아챈 회차 | 알아챈 판 평균 (알아챈 회차만) | 5판 이내 | "
             "그다음 10판 연습 손님 비율 평균 (5판 이내 회차만) | 회차 통과 (10회 중) | 가상 사용자 판정 | "
             "6~15판 고정 구간 연습 손님 비율 평균 |",
             "|---|---|---|---|---|---|---|---|---|"]
    for m, res in summary.items():
        for user, u in res["users"].items():
            ss = list(u["sessions"].values())
            noticed = [s["noticed_round"] for s in ss if s["noticed_round"] is not None]
            in_time = [s for s in ss if s["noticed_in_time"]]
            next_ratio = mean(s["next_window_practice"] / judge.NEXT_WINDOW for s in in_time) if in_time else None
            fixed = mean(s["fixed_window_practice"] / 10 for s in ss)
            lines.append(
                f"| {m} | {user} ({u['actual_weakness']}) | {len(noticed)}/{len(ss)} "
                f"(없음 {len(ss) - len(noticed)}) | {_fmt(mean(noticed) if noticed else None, 2)} | "
                f"{len(in_time)}/{len(ss)} | {_pct(next_ratio)} | "
                f"{u['passes']}/{u['session_count']} | {'통과' if u['passed'] else '실패'} | {_pct(fixed)} |")
    lines += ["", "## 합격 기준 4 판정과 결정 기록", "",
              "| 방식 | 가상 사용자 3종 모두 통과 | `type_matches_target = false`인 결정 수 (14.2) |",
              "|---|---|---|"]
    for m, res in summary.items():
        lines.append(f"| {m} | {'통과' if res['criterion_4'] else '실패'} | {res['type_mismatch']} |")
    lines += ["", "합격 기준 4의 공식 판정은 AI 코치에 적용한다. 위 두 방식은 비교 기준이다.", "",
              "## 회차별", "",
              "| 방식 | 가상 사용자 | 시드 | 알아챈 판 | 그다음 10판 연습 손님 | 회차 판정 | 6~15판 연습 손님 |",
              "|---|---|---|---|---|---|---|"]
    for m, res in summary.items():
        for user, u in res["users"].items():
            for seed, s in u["sessions"].items():
                k = "없음" if s["noticed_round"] is None else s["noticed_round"]
                nxt = "–" if s["next_window_practice"] is None else f"{s['next_window_practice']}/10"
                lines.append(f"| {m} | {user} | {seed} | {k} | {nxt} | "
                             f"{'통과' if s['passed'] else '실패'} | {s['fixed_window_practice']}/10 |")
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description="SPEC 13 comparison experiment")
    ap.add_argument("--methods", nargs="+", required=True)
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--summary", required=True, help="markdown file to write")
    ap.add_argument("--restart", action="store_true",
                    help="start the run id over instead of resuming it")
    ap.add_argument("--runs-dir", default=str(RUNS_DIR), help="where records go (default experiments/runs)")
    args = ap.parse_args(argv)
    try:
        records = run_experiment(args.methods, args.run_id, restart=args.restart,
                                 runs_dir=args.runs_dir)
    except ExperimentStopped:
        sys.exit(3)   # the message is already printed; the same command resumes
    except RunMismatch as exc:
        sys.exit(f"오류: {exc}")
    summary = summary_markdown(summarize(records), args.run_id,
                               f"experiments/runs/{args.run_id}.jsonl")
    Path(args.summary).parent.mkdir(parents=True, exist_ok=True)
    Path(args.summary).write_text(summary, encoding="utf-8")
    print(summary)


if __name__ == "__main__":
    main()
