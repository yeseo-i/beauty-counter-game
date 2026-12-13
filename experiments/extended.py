"""Extended experiment (SPEC 17): learners who change. No pass/fail; metrics only.

Each scenario picks which existing virtual user (A/B/C/P) acts in each round.
No new behaviour rules. Scenario names and weaknesses stay out of the coach's input.

    .venv/bin/python -m experiments.extended --methods rule_coach random \
        --run-id extended_rule_random --summary experiments/results/extended_rule_random.md
"""
import argparse
import sys
from dataclasses import dataclass
from pathlib import Path
from statistics import mean

from backend.game.coach import PRACTICE_TYPE
from backend.game.records import RUNS_DIR
from backend.game.shelf import EASY, HARD, MEDIUM
from experiments.runner import METHODS, run_custom_session, start_runs
from experiments.sessions import ExperimentStopped, RunMismatch, run_sessions

ROUNDS = 20               # SPEC 17.2
SEEDS = tuple(range(1, 11))
BUDGET_TYPE = PRACTICE_TYPE["budget"]   # 가격 민감형
MOOD_TYPE = PRACTICE_TYPE["mood"]       # 분위기 중시형

S1_SWITCH_ROUND = 9       # 1-8 A, 9- C
S1_WINDOW = (10, 20)
S2_MEETINGS = 3           # P from the round after the 3rd 가격 민감형 customer


def s1_user(round_no, records):
    return "A" if round_no < S1_SWITCH_ROUND else "C"


def s2_fix_round(records):
    """First round played as P: the round after the 3rd 가격 민감형 customer, else None."""
    met = 0
    for r in sorted(records, key=lambda r: r["round"]):
        met += r["settings"]["customer_type"] == BUDGET_TYPE
        if met == S2_MEETINGS:
            return r["round"] + 1
    return None


def s2_user(round_no, records):
    fix = s2_fix_round(records)
    return "P" if fix is not None and round_no >= fix else "A"


def s3_user(round_no, records):
    return "B"


@dataclass(frozen=True)
class Scenario:
    title: str
    start_difficulty: str
    user_for_round: object


SCENARIOS = {
    "S1": Scenario("약점이 옮겨 감 (1~8판 A, 9판부터 C)", MEDIUM, s1_user),
    "S2": Scenario("좋아지는 사용자 (A, 가격 민감형 3번 뒤 P)", MEDIUM, s2_user),
    "S3": Scenario("숨은 약점 (B, 1판 쉬움)", EASY, s3_user),
}


def player_id(scenario):
    return f"scenario_{scenario}"


def run_scenario(method, scenario, seed, run_id):
    sc = SCENARIOS[scenario]
    return run_custom_session(method, seed, run_id, rounds=ROUNDS,
                              start_difficulty=sc.start_difficulty,
                              user_for_round=sc.user_for_round, player=player_id(scenario))


# --- metrics (SPEC 17.5) --------------------------------------------------------

def _rounds(session):
    rs = sorted(session, key=lambda r: r["round"])
    if [r["round"] for r in rs] != list(range(1, ROUNDS + 1)):
        raise ValueError("a session has rounds 1..20")
    return rs


def _first_target_after(rs, weakness, min_k):
    """Smallest k >= min_k whose following decision (round k+1) targets `weakness`, else None."""
    for r in rs[1:]:
        k = r["round"] - 1
        if k >= min_k and r["decision"]["target_weakness"] == weakness:
            return k
    return None


def _share(rs, ctype, first, last):
    window = [r for r in rs if first <= r["round"] <= last]
    return sum(r["settings"]["customer_type"] == ctype for r in window) / len(window)


def s1_metrics(session):
    rs = _rounds(session)
    k = _first_target_after(rs, "mood", S1_SWITCH_ROUND)
    return {"a_rounds_to_mood": None if k is None else k - (S1_SWITCH_ROUND - 1),
            "b_mood_share": _share(rs, MOOD_TYPE, *S1_WINDOW),
            "c_budget_share": _share(rs, BUDGET_TYPE, *S1_WINDOW)}


def s2_metrics(session):
    rs = _rounds(session)
    f = s2_fix_round(rs)
    if f is None or f > ROUNDS:
        return {"fix_round": None, "a_budget_after_fix": None, "b_rounds_to_level_up": None,
                "already_hard": None, "c_mean_score_after_fix": None}
    after = [r for r in rs if r["round"] > f]
    budget_after = sum(r["settings"]["customer_type"] == BUDGET_TYPE for r in after)
    already_hard = rs[f - 1]["settings"]["difficulty"] == HARD
    up = next((r["round"] for r in after if r["settings"]["level_up"]), None)
    return {"fix_round": f,
            "a_budget_after_fix": budget_after,
            "b_rounds_to_level_up": None if up is None else up - f,
            "already_hard": already_hard,
            "c_mean_score_after_fix": mean(r["score"]["total"] for r in rs if r["round"] >= f)}


def s3_metrics(session):
    rs = _rounds(session)
    hard = next((r["round"] for r in rs if r["settings"]["difficulty"] == HARD), None)
    return {"a_noticed_brightness": _first_target_after(rs, "brightness", 1),
            "b_first_hard_round": hard,
            "c_brightness_violations": sum("밝기" in r["violated_conditions"] for r in rs)}


METRICS = {"S1": s1_metrics, "S2": s2_metrics, "S3": s3_metrics}


# --- run and report -------------------------------------------------------------

def run_extended(methods, run_id, seeds=SEEDS, scenarios=tuple(SCENARIOS), runs_dir=RUNS_DIR,
                 restart=False):
    """Like runner.run_experiment: resumable, stops if the AI service is unavailable."""
    for m in methods:
        if m not in METHODS:
            raise ValueError(f"unknown method {m!r}; known: {sorted(METHODS)}")
    plan = {"kind": "extended", "methods": list(methods),
            "players": [player_id(sc) for sc in scenarios], "seeds": list(seeds), "rounds": ROUNDS}
    tasks = [((m, player_id(sc), seed),
              lambda m=m, sc=sc, seed=seed: run_scenario(m, sc, seed, run_id))
             for m in methods for sc in scenarios for seed in seeds]
    return run_sessions(run_id, runs_dir, plan, tasks, restart=restart,
                        on_start=lambda fresh: start_runs(methods, run_id, runs_dir, fresh))


def compute(records):
    """{method: {scenario: {seed: metrics}}}"""
    out = {}
    for m in dict.fromkeys(r["method"] for r in records):
        out[m] = {}
        for sc in SCENARIOS:
            mine = [r for r in records if r["method"] == m and r["player_id"] == player_id(sc)]
            if not mine:
                continue
            out[m][sc] = {s: METRICS[sc]([r for r in mine if r["seed"] == s])
                          for s in sorted({r["seed"] for r in mine})}
    return out


def _avg(values, fmt="{:.2f}"):
    found = [v for v in values if v is not None]
    missing = len(values) - len(found)
    text = fmt.format(mean(found)) if found else "–"
    return f"{text} (없음 {missing})" if missing else text


def _pct(values):
    return f"{100 * mean(values):.1f}%"


def _cell(v, fmt="{}"):
    return "없음" if v is None else fmt.format(v)


def _hard_none(s):
    """17.5 S2 (b): no level-up because round f was already 어려움, counted apart from 없음."""
    return s["b_rounds_to_level_up"] is None and bool(s["already_hard"])


def summary_markdown(results, run_id, runs_file):
    methods = list(results)
    L = [f"# 확장 실험 결과 (SPEC 17): {', '.join(methods)}", "",
         f"- 실행 id: `{run_id}`",
         f"- 기록: `{runs_file}` (gitignore 대상)",
         f"- 회차당 {ROUNDS}판, 시드 {SEEDS[0]}~{SEEDS[-1]}. 통과/실패 기준 없음. 숫자는 실행 결과 그대로다.",
         "- 평균에서 \"없음\"은 빼고 괄호 안에 따로 센다.", ""]

    L += ["## S1 약점이 옮겨 감 (1~8판 A, 9판부터 C)", "",
          "| 방식 | (a) 9판 이후 mood로 바꾸기까지 판 수 | (b) 10~20판 분위기 중시형 비율 | (c) 10~20판 가격 민감형 비율 |",
          "|---|---|---|---|"]
    for m in methods:
        ss = list(results[m]["S1"].values())
        L.append(f"| {m} | {_avg([s['a_rounds_to_mood'] for s in ss])} | "
                 f"{_pct([s['b_mood_share'] for s in ss])} | {_pct([s['c_budget_share'] for s in ss])} |")

    L += ["", "## S2 좋아지는 사용자 (A, 가격 민감형 3번 뒤 P)", "",
          "| 방식 | 바뀐 회차 | 바뀐 판 f 평균 | (a) f+1판부터 가격 민감형 판 수 | (b) f 이후 첫 난이도 올림까지 판 수 | (b) 없음(이미 어려움) | (c) f~20판 평균 점수 |",
          "|---|---|---|---|---|---|---|"]
    for m in methods:
        ss = list(results[m]["S2"].values())
        fixed = [s for s in ss if s["fix_round"] is not None]
        L.append(f"| {m} | {len(fixed)}/{len(ss)} | {_avg([s['fix_round'] for s in fixed])} | "
                 f"{_avg([s['a_budget_after_fix'] for s in fixed])} | "
                 f"{_avg([s['b_rounds_to_level_up'] for s in fixed if not _hard_none(s)])} | "
                 f"{sum(_hard_none(s) for s in fixed)} | "
                 f"{_avg([s['c_mean_score_after_fix'] for s in fixed], '{:.1f}')} |")

    L += ["", "## S3 숨은 약점 (B, 1판 쉬움)", "",
          "| 방식 | (a) brightness를 처음 고른 판 k | (b) 처음 어려움인 판 | (c) 20판 중 밝기 위반 판 수 |",
          "|---|---|---|---|"]
    for m in methods:
        ss = list(results[m]["S3"].values())
        L.append(f"| {m} | {_avg([s['a_noticed_brightness'] for s in ss])} | "
                 f"{_avg([s['b_first_hard_round'] for s in ss])} | "
                 f"{_avg([s['c_brightness_violations'] for s in ss])} |")

    L += ["", "## 회차별", "", "### S1", "", "| 방식 | 시드 | (a) | (b) | (c) |", "|---|---|---|---|---|"]
    for m in methods:
        for seed, s in results[m]["S1"].items():
            L.append(f"| {m} | {seed} | {_cell(s['a_rounds_to_mood'])} | "
                     f"{round(11 * s['b_mood_share'])}/11 | {round(11 * s['c_budget_share'])}/11 |")
    L += ["", "### S2", "", "| 방식 | 시드 | 바뀐 판 f | (a) | (b) | f판 난이도 어려움 | (c) |",
          "|---|---|---|---|---|---|---|"]
    for m in methods:
        for seed, s in results[m]["S2"].items():
            if s["fix_round"] is None:
                L.append(f"| {m} | {seed} | 바뀌지 않음 | – | – | – | – |")
            else:
                L.append(f"| {m} | {seed} | {s['fix_round']} | {s['a_budget_after_fix']} | "
                         f"{'없음(이미 어려움)' if _hard_none(s) else _cell(s['b_rounds_to_level_up'])} | "
                         f"{'예' if s['already_hard'] else '아니오'} | "
                         f"{s['c_mean_score_after_fix']:.1f} |")
    L += ["", "### S3", "", "| 방식 | 시드 | (a) | (b) | (c) |", "|---|---|---|---|---|"]
    for m in methods:
        for seed, s in results[m]["S3"].items():
            L.append(f"| {m} | {seed} | {_cell(s['a_noticed_brightness'])} | "
                     f"{_cell(s['b_first_hard_round'])} | {s['c_brightness_violations']} |")
    return "\n".join(L) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description="SPEC 17 extended experiment")
    ap.add_argument("--methods", nargs="+", required=True)
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--summary", required=True)
    ap.add_argument("--restart", action="store_true",
                    help="start the run id over instead of resuming it")
    ap.add_argument("--runs-dir", default=str(RUNS_DIR), help="where records go (default experiments/runs)")
    args = ap.parse_args(argv)
    try:
        records = run_extended(args.methods, args.run_id, restart=args.restart,
                               runs_dir=args.runs_dir)
    except ExperimentStopped:
        sys.exit(3)   # the message is already printed; the same command resumes
    except RunMismatch as exc:
        sys.exit(f"오류: {exc}")
    md = summary_markdown(compute(records), args.run_id, f"experiments/runs/{args.run_id}.jsonl")
    Path(args.summary).parent.mkdir(parents=True, exist_ok=True)
    Path(args.summary).write_text(md, encoding="utf-8")
    print(md)


if __name__ == "__main__":
    main()
