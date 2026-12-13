"""Experiments stop when the AI service is unavailable and resume with the same command
(SPEC 11.5, experiments/sessions.py). Fake AI only; every file goes to tmp_path.

Checked: a 429 that persists (and a timeout) stops the run with every finished session
saved and no partial session; running again does not call the AI for finished sessions,
reruns the stopped session from round 1, and ends with the same records as one
uninterrupted run. Also: transcripts append across runs, the meta file guards the run
id, a session cut off mid-write is dropped, and restart starts over.
"""
import copy
import json

import httpx
import pytest

from backend.game import coach_ai
from backend.game.coach_ai import AICoach, LLMConfig
from experiments import extended, runner
from experiments.fake_llm import FakeLLM, simple_policy
from experiments.sessions import ExperimentStopped, RunMismatch, paths

CONFIG = LLMConfig("http://fake-llm.invalid/v1", "fake-model", "sk-FAKE-resume-key")
USERS, SEEDS = ("A", "C"), (1, 2)          # 4 sessions x 14 decisions


@pytest.fixture(autouse=True)
def no_llm_env(monkeypatch):
    for name in coach_ai.ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(coach_ai, "ENV_FILE", None)


def use_fake(monkeypatch, fake):
    coach = AICoach(CONFIG, transport=fake.transport, sleep=lambda s: None)
    monkeypatch.setitem(runner.METHODS, "ai_coach", runner.ai_method(coach))
    return coach


def failing_from(start, failure, count):
    """simple_policy, except requests start..start+count-1 (1-based) get `failure`."""
    n = {"i": 0}

    def answer(body):
        n["i"] += 1
        if start <= n["i"] < start + count:
            return failure() if callable(failure) else failure
        return simple_policy(body)
    return answer


def normalized(records):
    """Records without what legitimately differs between runs (time, transcript ids)."""
    out = copy.deepcopy(records)
    for r in out:
        t = r["decision"]["ai_trace"]
        if t is not None:
            t.pop("elapsed_ms")
            t.pop("transcript_id")
    return out


def session_keys(records):
    return list(dict.fromkeys((r["method"], r["player_id"], r["seed"]) for r in records))


def run_criterion_4(tmp_path, run_id="r"):
    return runner.run_experiment(["ai_coach"], run_id, users=USERS, seeds=SEEDS, runs_dir=tmp_path)


@pytest.mark.parametrize("failure,count,words", [
    (429, 3, "429"),                                        # 429 three times: retries used up
    (lambda: httpx.ReadTimeout("no answer"), 1, "시간 초과"),
])
def test_stop_then_resume_equals_one_run(monkeypatch, tmp_path, failure, count, words):
    # Reference: one uninterrupted run.
    ref_fake = FakeLLM()
    use_fake(monkeypatch, ref_fake)
    reference = run_criterion_4(tmp_path / "ref")
    per_session = {}
    for r in reference:
        if r["round"] > 1:
            key = (r["method"], r["player_id"], r["seed"])
            per_session[key] = per_session.get(key, 0) + r["decision"]["ai_trace"]["http_requests"]
    assert len(per_session) == 4

    # The service fails in the middle of session 3.
    start = per_session[session_keys(reference)[0]] + per_session[session_keys(reference)[1]] + 5
    stop_fake = FakeLLM(policy=failing_from(start, failure, count))
    use_fake(monkeypatch, stop_fake)
    with pytest.raises(ExperimentStopped, match=words):
        run_criterion_4(tmp_path / "run")
    runs_file, meta_file = paths(tmp_path / "run", "r")
    saved = [json.loads(x) for x in runs_file.read_text(encoding="utf-8").splitlines()]
    assert session_keys(saved) == session_keys(reference)[:2]        # nothing from session 3
    assert len(saved) == 2 * 15
    assert json.loads(meta_file.read_text(encoding="utf-8"))["complete"] is False
    assert len(stop_fake.requests) == start + count - 1

    # Same command again: resumes.
    resume_fake = FakeLLM()
    use_fake(monkeypatch, resume_fake)
    final = run_criterion_4(tmp_path / "run")
    later = session_keys(reference)[2:]
    assert len(resume_fake.requests) == sum(per_session[k] for k in later)   # no call for sessions 1-2
    assert normalized(final) == normalized(reference)
    on_disk = [json.loads(x) for x in runs_file.read_text(encoding="utf-8").splitlines()]
    assert normalized(on_disk) == normalized(reference)
    assert json.loads(meta_file.read_text(encoding="utf-8"))["complete"] is True
    assert runner.summarize(final) == runner.summarize(reference)

    # The transcript keeps every request of both runs, with distinct decision ids.
    transcript = runner.transcript_path("r", tmp_path / "run")
    lines = [json.loads(x) for x in transcript.read_text(encoding="utf-8").splitlines()]
    assert len(lines) == len(stop_fake.requests) + len(resume_fake.requests)
    ids = [r["decision"]["ai_trace"]["transcript_id"] for r in final if r["round"] > 1]
    assert len(set(ids)) == len(ids) and set(ids) <= {e["transcript_id"] for e in lines}
    assert CONFIG.api_key not in transcript.read_text(encoding="utf-8")


def test_extended_stop_then_resume(monkeypatch, tmp_path):
    use_fake(monkeypatch, FakeLLM())
    reference = extended.run_extended(["ai_coach"], "e", seeds=(1, 2), scenarios=("S1", "S3"),
                                      runs_dir=tmp_path / "ref")
    use_fake(monkeypatch, FakeLLM(policy=failing_from(30, 429, 3)))
    with pytest.raises(ExperimentStopped):
        extended.run_extended(["ai_coach"], "e", seeds=(1, 2), scenarios=("S1", "S3"),
                              runs_dir=tmp_path / "run")
    use_fake(monkeypatch, FakeLLM())
    final = extended.run_extended(["ai_coach"], "e", seeds=(1, 2), scenarios=("S1", "S3"),
                                  runs_dir=tmp_path / "run")
    assert normalized(final) == normalized(reference)
    assert extended.compute(final) == extended.compute(reference)


def test_finished_run_is_not_run_again(monkeypatch, tmp_path):
    use_fake(monkeypatch, FakeLLM())
    first = run_criterion_4(tmp_path)
    again = FakeLLM()
    use_fake(monkeypatch, again)
    assert run_criterion_4(tmp_path) == first and again.requests == []


def test_restart_runs_everything_again(monkeypatch, tmp_path):
    use_fake(monkeypatch, FakeLLM())
    first = run_criterion_4(tmp_path)
    again = FakeLLM()
    use_fake(monkeypatch, again)
    second = runner.run_experiment(["ai_coach"], "r", users=USERS, seeds=SEEDS,
                                   runs_dir=tmp_path, restart=True)
    assert normalized(second) == normalized(first) and len(again.requests) > 0


def test_other_experiment_under_same_run_id_is_refused(monkeypatch, tmp_path):
    use_fake(monkeypatch, FakeLLM())
    run_criterion_4(tmp_path)
    with pytest.raises(RunMismatch):
        runner.run_experiment(["ai_coach"], "r", users=USERS, seeds=(1, 2, 3), runs_dir=tmp_path)


def test_session_cut_off_mid_write_is_run_again(monkeypatch, tmp_path):
    use_fake(monkeypatch, FakeLLM())
    reference = run_criterion_4(tmp_path / "ref")
    use_fake(monkeypatch, FakeLLM(policy=failing_from(10 ** 9, 429, 1)))
    run_criterion_4(tmp_path / "run")
    runs_file, meta_file = paths(tmp_path / "run", "r")
    lines = runs_file.read_text(encoding="utf-8").splitlines()
    # As if the process died while writing session 2: 7 of its lines, the last one cut.
    runs_file.write_text("\n".join(lines[:15 + 6]) + "\n" + lines[21][:40], encoding="utf-8")
    meta = json.loads(meta_file.read_text(encoding="utf-8"))
    meta_file.write_text(json.dumps(dict(meta, complete=False)), encoding="utf-8")
    use_fake(monkeypatch, FakeLLM())
    assert normalized(run_criterion_4(tmp_path / "run")) == normalized(reference)


def test_rule_and_random_runs_unchanged(tmp_path):
    """Methods without AI never stop; an old file without meta is replaced as before."""
    runs_file, _ = paths(tmp_path, "old")
    runs_file.write_text('{"old": true}\n', encoding="utf-8")
    recs = runner.run_experiment(["rule_coach", "random"], "old", users=("A",), seeds=(1,),
                                 runs_dir=tmp_path)
    assert len(recs) == 2 * 15 and '"old": true' not in runs_file.read_text(encoding="utf-8")


# --- LLM_MIN_INTERVAL ------------------------------------------------------------------

class FakeClock:
    def __init__(self):
        self.now = 100.0
        self.sleeps = []

    def clock(self):
        return self.now

    def sleep(self, s):
        self.sleeps.append(round(s, 6))
        self.now += s


def test_min_interval_spaces_requests(monkeypatch):
    clock = FakeClock()
    cfg = LLMConfig("http://x/v1", "m", "k", min_interval=2.5)
    fake = FakeLLM(script=[429, json.dumps({"tool": "get_round_detail", "round": 1}),
                           json.dumps({"customer_type": "가격 민감형", "difficulty": "보통",
                                       "hint": False, "level_up": False,
                                       "target_weakness": "budget", "reason": "x"})])
    coach = AICoach(cfg, transport=fake.transport, sleep=clock.sleep, clock=clock.clock)
    monkeypatch.setitem(runner.METHODS, "ai_coach", runner.ai_method(coach))
    runner.run_custom_session("ai_coach", 1, "t", rounds=2, start_difficulty="보통",
                              user_for_round=lambda n, r: "A", player="p")
    # request 1 at t=100 -> 429, retry wait 1s, then pad to 2.5s -> request 2 at 102.5,
    # request 3 (after the tool) at 105.
    assert clock.sleeps == [1.0, 1.5, 2.5] and len(fake.requests) == 3


def test_min_interval_from_settings(tmp_path):
    f = tmp_path / ".env"
    f.write_text("LLM_MIN_INTERVAL=2.1\n", encoding="utf-8")
    assert LLMConfig.load(env={}, env_file=f).min_interval == 2.1
    assert LLMConfig.load(env={}, env_file=None).min_interval == 0.0
    assert LLMConfig.load(env={"LLM_MIN_INTERVAL": "abc"}, env_file=None).min_interval == 0.0


def test_command_line_stops_with_code_3_and_resumes(monkeypatch, tmp_path, capsys):
    summary = tmp_path / "summary.md"
    argv = ["--methods", "ai_coach", "--run-id", "cli", "--summary", str(summary),
            "--runs-dir", str(tmp_path / "runs")]
    use_fake(monkeypatch, FakeLLM(policy=failing_from(60, 429, 3)))
    with pytest.raises(SystemExit) as stop:
        runner.main(argv)
    assert stop.value.code == 3 and not summary.exists()
    err = capsys.readouterr().err
    assert "멈춤" in err and "같은 명령으로 다시 실행하면 이어서 진행" in err
    use_fake(monkeypatch, FakeLLM())
    runner.main(argv)
    assert "이어서 실행" in capsys.readouterr().err and summary.exists()
