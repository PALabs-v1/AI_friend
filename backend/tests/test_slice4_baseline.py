"""Tests for the slice 4 baseline harness
(`docs/brain-v4/results/slice-04/baseline/REVIEW.md`).

No model is called. The real `ClaudeCodeClient` runs against
`tests/fixtures/fake_claude_cli.py`, and the end-to-end tests start the real
harness processes. B and M numbers refer to the review's findings.
"""

from __future__ import annotations

import asyncio
import json
import math
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from evals.brainbench.baseline import slice4_baseline as job
from evals.brainbench.baseline import slice4_env as design
from evals.brainbench.baseline.slice4_client import (
    GENERATE_ERROR,
    LIMIT_RE,
    NOTICE_RE,
    STREAM_ERROR,
    GuardedClient,
)
from evals.brainbench.baseline.slice4_run import invalid_reasons
from evals.brainbench.baseline.slice4_summary import run_path, summarize
from evals.lifesim.generate import build

BACKEND = Path(__file__).resolve().parents[1]
FAKE_CLI = BACKEND / "tests" / "fixtures" / "fake_claude_cli.py"
APPRAISAL = "deep appraisal dimensions"


class Fake:
    """The fake CLI, its rules and the log of calls it received."""

    def __init__(self, root: Path) -> None:
        self.executable = root / "claude"
        self.executable.write_text(
            f"#!{sys.executable}\nimport runpy\n"
            f"runpy.run_path({str(FAKE_CLI)!r}, run_name='__main__')\n"
        )
        self.executable.chmod(0o755)
        self.control = root / "control.json"
        self.set()

    def set(self, *rules: dict, **config) -> None:
        self.control.write_text(json.dumps({"rules": list(rules), **config}))
        for stale in self.control.parent.glob("control.json.*"):
            stale.unlink()

    def calls(self) -> list[dict]:
        log = Path(f"{self.control}.log")
        if not log.exists():
            return []
        return [json.loads(line) for line in log.read_text().splitlines()]


@pytest.fixture
def fake(tmp_path, monkeypatch):
    stand_in = Fake(tmp_path)
    monkeypatch.setenv("FAKE_CLAUDE_CONTROL", str(stand_in.control))
    return stand_in


def _client(fake: Fake) -> GuardedClient:
    return GuardedClient(
        design.MODEL,
        {"arm": "current", "seed": 1000, "repeat": 0},
        executable=str(fake.executable),
        timeout=30,
        retry_delays=(0.0,),
    )


async def _stream(client: GuardedClient, prompt: str) -> str:
    return "".join([chunk async for chunk in client.generate_stream(prompt)])


# --- retries and stops (B3, B4) ------------------------------------------


@pytest.mark.parametrize("streaming", [False, True])
async def test_a_failed_call_is_retried_and_every_attempt_is_recorded(fake, streaming):
    fake.set({"match": "hello", "mode": "fail", "times": 2})
    client = _client(fake)
    reply = await (_stream(client, "hello") if streaming else client.generate("hello"))
    assert reply == "okay."
    assert [(c["call_id"], c["attempt"], c["failed"]) for c in client.calls] == [
        (1, 1, True),
        (1, 2, True),
        (1, 3, False),
    ]
    assert "connection reset" in client.calls[0]["diagnostic"]
    assert client.stop_reason is None


async def test_a_call_gets_at_most_two_retries(fake):
    fake.set({"match": "hello", "mode": "fail"})
    client = _client(fake)
    assert await client.generate("hello") == GENERATE_ERROR
    assert len(fake.calls()) == 3
    assert client.stop_reason is None


@pytest.mark.parametrize(
    ("mode", "streaming"),
    [
        ("limit_stdout", False),
        ("limit_stderr", False),
        ("limit_stderr", True),
        ("limit_stream", True),
    ],
)
async def test_a_usage_limit_stops_every_further_call(fake, mode, streaming):
    fake.set({"match": "hello", "mode": mode})
    client = _client(fake)
    reply = await (_stream(client, "hello") if streaming else client.generate("hello"))
    assert reply == (STREAM_ERROR if streaming else GENERATE_ERROR)
    assert client.stop_reason == "usage_limit"
    assert "session limit" in client.stop_detail
    await client.generate("another prompt")
    assert len(fake.calls()) == 1  # no retry, and nothing after the stop


async def test_calls_that_keep_failing_stop_the_run(fake):
    fake.set({"match": "hello", "mode": "fail"})
    client = _client(fake)
    for _ in range(5):
        await client.generate("hello")
    assert client.stop_reason == "repeated_failures"
    assert len(fake.calls()) == 9  # three calls, three attempts each


@pytest.mark.parametrize(
    "message",
    [
        "You've hit your session limit · resets 3pm",
        "Claude AI usage limit reached|1760000000",
        "you have reached your weekly usage limit",
        "You’ve hit your limit",
        "Credit balance is too low",
    ],
)
def test_known_limit_wording_is_recognised(message):
    assert LIMIT_RE.search(message) and NOTICE_RE.search(message)


@pytest.mark.parametrize(
    "reply",
    [
        "It sounds like you reached your limit with that job.",
        "Everyone has a limit. You can rest now.",
        '{"goal_congruence": 0.1, "norm_alignment": 1.0, "expectedness": 0.5}',
    ],
)
def test_an_ordinary_reply_is_not_mistaken_for_a_limit_notice(reply):
    assert not NOTICE_RE.search(reply)


async def test_a_cancelled_call_is_not_counted_as_a_failure(fake):
    client = _client(fake)
    task = asyncio.create_task(client.generate("hello"))
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert [(c["cancelled"], c["failed"]) for c in client.calls] == [(True, False)]


# --- appraisal accounting (B2, B6) ---------------------------------------


def test_each_turn_without_an_applied_appraisal_is_named():
    def entry(turn, **flags):
        base = {"applied": False, "call_failed": False, "cancelled": False}
        return {"turn_index": turn, **base, **flags}

    log = [
        entry(1, applied=True),
        entry(2, call_failed=True),
        entry(3),
        entry(4, cancelled=True),
    ]
    assert invalid_reasons(log, 5) == [
        {"turn_index": 2, "reason": "appraisal_call_failed_after_retries"},
        {"turn_index": 3, "reason": "appraisal_reply_unreadable"},
        {"turn_index": 4, "reason": "appraisal_cancelled"},
        {"turn_index": 5, "reason": "appraisal_did_not_run"},
    ]


# --- pinned settings and design (B7, D-077, D-078, m1) -------------------


def test_pinned_environment_removes_every_setting_and_adds_only_the_arm_flag(
    tmp_path,
):
    base = {
        "PATH": "/bin",
        "HOME": "/h",
        "NODE_EXTRA_CA_CERTS": "/c",
        "AFFECT_USER_INPUT_ENABLED": "true",
        "llm_intent_classification_enabled": "false",
        "ALLOWED_ORIGINS": "x",
        "BIOGRAPHY_PATH": "/secret/biography.md",
        "ANTHROPIC_API_KEY": "k",
    }
    empty = tmp_path / "empty.env"
    plain = design.pinned_env("current", empty, base)
    assert plain == {
        "PATH": "/bin",
        "HOME": "/h",
        "NODE_EXTRA_CA_CERTS": "/c",
        "AI_FRIEND_ENV_PATH": str(empty),
    }
    winner = design.pinned_env("winner", empty, base)
    assert winner == plain | {"AFFECT_USER_INPUT_ENABLED": "true"}


def test_the_appraisal_question_flag_is_pinned_off_in_every_arm(tmp_path):
    flag = "APPRAISAL_USER_FEELING_ENABLED"
    assert flag in design.SLICE_FLAGS
    assert not any(flag in flags for flags in design.ARM_FLAGS.values())
    env = design.pinned_env("current", tmp_path / "empty.env", {flag: "true"})
    assert flag not in env


def test_a_run_refuses_unpinned_settings(tmp_path):
    env_file = tmp_path / "not-empty.env"
    env_file.write_text("DEBUG=true\n")
    env = design.pinned_env("current", env_file)
    env["AFFECT_USER_INPUT_ENABLED"] = "true"
    proc = subprocess.run(
        [sys.executable, "-m", job.RUN_MODULE, "--arm", "current", "--identity"],
        cwd=BACKEND,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 2
    assert "empty file" in proc.stderr
    assert "AFFECT_USER_INPUT_ENABLED must be False" in proc.stderr


def test_stand_in_embedding_is_repeatable_unit_length_and_ranks_by_overlap():
    def dot(a, b):
        return sum(x * y for x, y in zip(a, b, strict=True))

    one = design.stand_in_embedding("I love green tea in the morning", 768)
    assert one == design.stand_in_embedding("I love green tea in the morning", 768)
    assert math.isclose(dot(one, one), 1.0)
    near = design.stand_in_embedding("green tea every morning", 768)
    far = design.stand_in_embedding("the quarterly budget meeting", 768)
    assert dot(one, near) > dot(one, far)
    assert math.isclose(sum(v * v for v in design.stand_in_embedding("", 8)), 1.0)


def test_an_unregistered_seed_is_refused():
    with pytest.raises(ValueError, match="registered seed list"):
        design.seed_archetype(1005)


def test_run_refuses_without_permission_to_call_a_model(tmp_path, capsys):
    assert job.main(["run", "--raw", str(tmp_path / "raw")]) == 1
    assert "go-ahead" in capsys.readouterr().err
    assert not (tmp_path / "raw").exists()


# --- isolation -----------------------------------------------------------

_BLOCKED_PROBE = """
import asyncio, socket, sys
from evals.brainbench.baseline.slice4_run import block_network

attempted = set()
block_network(attempted)
address = ("127.0.0.1", int(sys.argv[1]))


async def via_asyncio():
    await asyncio.open_connection(*address)


for connect in (
    lambda: socket.create_connection(address, timeout=2),
    lambda: asyncio.run(via_asyncio()),
):
    try:
        connect()
    except OSError as exc:
        print(type(exc).__name__)
    else:
        print("connected")
print(sorted(attempted))
"""


def test_a_run_process_cannot_reach_a_service_that_is_up():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        listener.setblocking(False)
        port = listener.getsockname()[1]
        proc = subprocess.run(
            [sys.executable, "-c", _BLOCKED_PROBE, str(port)],
            cwd=BACKEND,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr
        assert proc.stdout.splitlines() == [
            "ConnectionRefusedError",
            "ConnectionRefusedError",
            f"['127.0.0.1:{port}']",
        ]
        with pytest.raises(BlockingIOError):  # nothing ever reached it
            listener.accept()


# --- resume and manifest (B4) --------------------------------------------


def test_resume_keeps_finished_runs_and_repeats_the_rest(tmp_path):
    states = ["ok", "invalid", "aborted", "failed", None, "broken"]
    jobs = [("current", 1000, n) for n in range(len(states))]
    for one, state in zip(jobs, states, strict=True):
        path = run_path(tmp_path, *one)
        path.parent.mkdir(parents=True, exist_ok=True)
        if state == "broken":
            path.write_text('{"status": "o')
        elif state:
            path.write_text(json.dumps({"status": state}))
    assert [j[2] for j in job.plan_jobs(tmp_path, jobs, False)] == [2, 3, 4, 5]
    assert [j[2] for j in job.plan_jobs(tmp_path, jobs, True)] == [1, 2, 3, 4, 5]
    job.archive(tmp_path, jobs[2])
    run_path(tmp_path, *jobs[2]).write_text('{"status": "aborted"}')
    job.archive(tmp_path, jobs[2])
    kept = sorted(p.name for p in (tmp_path / "_archive" / "current").iterdir())
    assert kept == ["seed1000_rep2.1.json", "seed1000_rep2.2.json"]


@pytest.mark.parametrize("field", ["code_tree", "settings_fingerprint", "cli_version"])
def test_runs_from_different_code_settings_or_cli_are_never_mixed(tmp_path, field):
    shape = {"seeds": [1000], "repeats": 1, "turns": 60, "max_turns": None}
    identity = {"code_tree": "a", "settings_fingerprint": "b", "cli_version": "c"}
    manifest = job.update_manifest(tmp_path, ["current"], shape, {"current": identity})
    design.atomic_write_json(tmp_path / "manifest.json", manifest)
    changed = {"current": identity | {field: "new"}}
    with pytest.raises(job.Refused, match=field):
        job.update_manifest(tmp_path, ["current"], shape, changed)
    with pytest.raises(job.Refused, match="different design"):
        job.update_manifest(
            tmp_path, ["current"], shape | {"max_turns": 5}, {"current": identity}
        )


# --- scoring (M1, M2, D-048, D-050) --------------------------------------

_IDENTITY = {
    "code_tree": "t",
    "settings_fingerprint": "f",
    "model": design.MODEL,
    "cli_version": "v",
    "embedder": design.EMBEDDER_ID,
}
_RECORD_IDENTITY = {
    "code_revision": "t",
    "settings_fingerprint": "f",
    "model_requested": design.MODEL,
    "cli_version": "v",
    "embedder": design.EMBEDDER_ID,
}


def _write_set(raw: Path, deltas: dict[str, list[float]], **shape) -> None:
    """A synthetic data set. `deltas[arm][repeat]` is the share of positive
    turns that move mood up more than every negative turn.
    """
    shape = {
        "seeds": list(design.DEFAULT_SEEDS),
        "repeats": 5,
        "turns": 60,
        "max_turns": None,
    } | shape
    design.atomic_write_json(
        raw / "manifest.json",
        {"design": shape, "arms": {a: _IDENTITY for a in deltas}, "probes": []},
    )
    for arm, by_repeat in deltas.items():
        for repeat, target in enumerate(by_repeat):
            for seed in shape["seeds"]:
                wins = round((target + 1) / 2 * 20)
                outcomes = [
                    {
                        "turn_id": f"p{i}",
                        "valence_delta": 1.0 if i < wins else -1.0,
                        "oracle_user_valence": 0.5,
                    }
                    for i in range(20)
                ] + [
                    {"turn_id": "n", "valence_delta": 0.0, "oracle_user_valence": -0.5}
                ]
                design.atomic_write_json(
                    run_path(raw, arm, seed, repeat),
                    {
                        **_RECORD_IDENTITY,
                        "arm": arm,
                        "seed": seed,
                        "repeat": repeat,
                        "status": "ok",
                        "n_turns_replayed": 60,
                        "calls": [],
                        "outcomes": outcomes,
                        "invalid_turns": [],
                    },
                )


@pytest.mark.parametrize(
    ("winner", "shuffled", "verdict"),
    [
        ([0.6] * 5, [0.0] * 5, "pass"),
        ([0.3] * 5, [0.0] * 5, "fail"),  # gap below 0.33
        ([0.6, 0.6, 0.6, 0.6, 0.4], [0.0] * 5, "void_not_measurable_at_this_tier"),
    ],
)
def test_the_registered_pass_rule(tmp_path, winner, shuffled, verdict):
    _write_set(tmp_path, {"winner": winner, "winner_shuffled": shuffled})
    assert summarize(tmp_path)["comparisons"]["winner"]["verdict"] == verdict


def test_a_noisy_baseline_voids_the_winner_rule(tmp_path):
    _write_set(
        tmp_path,
        {
            "current": [0.0, 0.0, 0.0, 0.0, 0.4],
            "shuffled": [0.0] * 5,
            "winner": [0.6] * 5,
            "winner_shuffled": [0.0] * 5,
        },
    )
    result = summarize(tmp_path)["comparisons"]
    assert result["winner"]["verdict"] == "void_not_measurable_at_this_tier"


def test_a_repeat_with_a_missing_seed_is_left_out_and_reported(tmp_path):
    _write_set(tmp_path, {"current": [0.0] * 5, "shuffled": [0.0] * 5})
    run_path(tmp_path, "current", 1004, 1).unlink()
    run_path(tmp_path, "current", 1003, 2).write_text('{"status": "o')
    bad = run_path(tmp_path, "current", 1002, 3)
    record = json.loads(bad.read_text())
    record |= {"status": "invalid", "invalid_turns": [{"turn_index": 1}]}
    bad.write_text(json.dumps(record))
    result = summarize(tmp_path)
    arm = result["arms"]["current"]
    assert arm["complete_repeats"] == 2
    assert [r["seeds_not_ok"] for r in arm["repeats_left_out"]] == [
        {"1004": "missing"},
        {"1003": "unreadable"},
        {"1002": "invalid"},
    ]
    assert len(arm["invalid_runs"]) == 1
    assert result["comparisons"]["baseline"]["verdict"] == "incomplete"


@pytest.mark.parametrize("key", sorted(_RECORD_IDENTITY))
def test_a_run_file_from_elsewhere_is_neither_scored_nor_kept(tmp_path, key):
    _write_set(tmp_path, {"current": [0.0] * 5, "shuffled": [0.0] * 5})
    path = run_path(tmp_path, "current", 1002, 4)
    record = json.loads(path.read_text()) | {key: "other"}
    path.write_text(json.dumps(record))
    result = summarize(tmp_path)
    assert result["arms"]["current"]["repeats_left_out"] == [
        {"repeat": 4, "seeds_not_ok": {"1002": "not_from_this_data_set"}}
    ]
    assert result["comparisons"]["baseline"]["verdict"] == "incomplete"
    with pytest.raises(job.Refused, match="does not come from this data set"):
        job.refuse_foreign_runs(
            tmp_path, [("current", 1002, 4)], {"current": _IDENTITY}
        )


def test_calls_spent_on_repeated_and_killed_runs_are_still_counted(tmp_path):
    _write_set(tmp_path, {"current": [0.0] * 5, "shuffled": [0.0] * 5})

    def call(attempt, failed):
        return {"call_id": 1, "attempt": attempt, "failed": failed, "turn_index": 1}

    old = tmp_path / "_archive" / "current"
    design.atomic_write_json(
        old / "seed1000_rep0.1.json",
        {
            "status": "aborted",
            "calls": [call(1, True), call(2, False) | {"cli_notices": ["403"]}],
        },
    )
    design.atomic_write_json(
        old / "seed1001_rep0.1.json",
        {"status": "aborted", "calls": [], "attempts_before_stop": 7},
    )
    path = run_path(tmp_path, "current", 1002, 0)
    record = json.loads(path.read_text()) | {"calls": [call(1, False)]}
    path.write_text(json.dumps(record))
    arm = summarize(tmp_path)["arms"]["current"]
    assert arm["spent_including_archived"] == {
        "runs": 27,
        "attempts": 10,
        "retries": 1,
        "failed_attempts": 1,
        "attempts_with_cli_notices": 1,
    }
    assert (arm["attempts"], arm["retries"]) == (1, 0)


def test_only_the_approved_design_gives_a_verdict(tmp_path):
    _write_set(tmp_path, {"current": [0.0] * 5, "shuffled": [0.0] * 5}, max_turns=60)
    verdict = summarize(tmp_path)["comparisons"]["baseline"]["verdict"]
    assert verdict == "not_a_result_not_the_approved_design"


# --- end to end through the real harness processes -----------------------


def _run(fake: Fake, raw: Path, *extra: str) -> int:
    return job.main(
        [
            "run",
            "--allow-model-calls",
            "--allow-dirty",
            "--raw",
            str(raw),
            "--cli-executable",
            str(fake.executable),
            "--retry-delays",
            "0",
            "--repeats",
            "1",
            *extra,
        ]
    )


def _records(raw: Path) -> dict[tuple[str, int], dict]:
    found = (json.loads(p.read_text()) for p in raw.glob("*/seed*.json"))
    return {(r["arm"], r["seed"]): r for r in found if "arm" in r}


def test_parallel_runs_store_memories_on_pinned_settings(fake, tmp_path, monkeypatch):
    """B1, B5, B7: every turn is labelled REMEMBER, which used to lose the
    whole run, and the parent environment tries to change the settings.
    """
    monkeypatch.setenv("AFFECT_USER_INPUT_ENABLED", "true")
    monkeypatch.setenv("LLM_INTENT_CLASSIFICATION_ENABLED", "false")
    fake.set(intent="REMEMBER")
    raw = tmp_path / "raw"
    code = _run(
        fake, raw, "--seeds", "1000,1001", "--max-turns", "8", "--concurrency", "4"
    )
    assert code == 0
    records = _records(raw)
    assert {k: r["status"] for k, r in records.items()} == {
        (arm, seed): "ok" for arm in ("current", "shuffled") for seed in (1000, 1001)
    }
    for record in records.values():
        assert record["n_turns_replayed"] == 8
        assert not any(record["flags"].values())
        assert record["embedder"] == design.EMBEDDER_ID
        # The memory store reaches for Qdrant while it is built; it must not get
        # there, whether or not one is running on this machine.
        assert record["blocked_connections"] == ["127.0.0.1:6333"]
    assert len({r["settings_fingerprint"] for r in records.values()}) == 1
    # Model intent classification is on, as in the code defaults.
    assert sum(c["kind"] == "classify" for c in fake.calls()) == 32


def test_a_failing_run_invalidates_itself_and_not_its_neighbor(fake, tmp_path):
    """B2, B6: unreadable and failed appraisals are caught, per run."""
    own = [t.text for t in build(1000, design.seed_archetype(1000), "60t")[1][:4]]
    other = {t.text for t in build(1001, design.seed_archetype(1001), "60t")[1][:4]}
    unreadable, failing = [t for t in own if t not in other][:2]
    fake.set(
        {"match": f'User statement: "{unreadable}"', "mode": "garbage"},
        {"match": f'User statement: "{failing}"', "mode": "fail"},
    )
    raw = tmp_path / "raw"
    code = _run(
        fake,
        raw,
        "--arms",
        "current",
        "--seeds",
        "1000,1001",
        "--max-turns",
        "4",
        "--concurrency",
        "2",
    )
    assert code == 0
    records = _records(raw)
    assert records["current", 1001]["status"] == "ok"
    bad = records["current", 1000]
    assert bad["status"] == "invalid"
    assert {t["reason"] for t in bad["invalid_turns"]} == {
        "appraisal_reply_unreadable",
        "appraisal_call_failed_after_retries",
    }


def test_a_usage_limit_stops_the_job_and_resume_repeats_the_run(fake, tmp_path, capsys):
    """B4."""
    fake.set({"match": APPRAISAL, "mode": "limit_stdout"})
    raw = tmp_path / "raw"
    args = ("--arms", "current", "--seeds", "1000,1001", "--max-turns", "6")
    assert _run(fake, raw, *args) == 75
    records = _records(raw)
    assert list(records) == [("current", 1000)]  # the second run never started
    stopped = records["current", 1000]
    assert (stopped["status"], stopped["stop_reason"]) == ("aborted", "usage_limit")
    modes = [c["mode"] for c in fake.calls()]
    assert modes.count("limit_stdout") == 1
    # Only a call already in flight may follow the one that hit the limit.
    assert len(modes) - modes.index("limit_stdout") <= 2

    fake.set()
    assert _run(fake, raw, *args) == 0
    assert {r["status"] for r in _records(raw).values()} == {"ok"}
    kept = list((raw / "_archive" / "current").iterdir())
    assert [p.name for p in kept] == ["seed1000_rep0.1.json"]

    # Without its manifest the folder must not take in runs it cannot vouch for.
    (raw / "manifest.json").unlink()
    path = run_path(raw, "current", 1001, 0)
    record = json.loads(path.read_text()) | {"code_revision": "older-code"}
    path.write_text(json.dumps(record))
    before = len(fake.calls())
    assert _run(fake, raw, *args) == 1
    assert "does not come from this data set" in capsys.readouterr().err
    assert len(fake.calls()) == before and not (raw / "manifest.json").exists()


def test_too_many_invalid_runs_stop_the_job(fake, tmp_path):
    fake.set({"match": APPRAISAL, "mode": "garbage"})
    raw = tmp_path / "raw"
    code = _run(
        fake,
        raw,
        "--arms",
        "current",
        "--seeds",
        "1000,1001,1002",
        "--max-turns",
        "2",
        "--max-invalid-runs",
        "0",
    )
    assert code == 75
    assert [r["status"] for r in _records(raw).values()] == ["invalid"]


def test_an_invalid_run_is_run_once_more_then_the_job_asks_for_help(
    fake, tmp_path, capsys
):
    """D-085."""
    fake.set({"match": APPRAISAL, "mode": "garbage"})
    raw = tmp_path / "raw"
    args = ("--arms", "current", "--seeds", "1000", "--max-turns", "2")
    assert _run(fake, raw, *args) == 0  # invalid once: reported, not stopped
    assert _run(fake, raw, *args, "--rerun-invalid") == 75
    assert "second time" in capsys.readouterr().out
    before = len(fake.calls())
    assert _run(fake, raw, *args, "--rerun-invalid") == 1
    assert "invalid twice" in capsys.readouterr().err
    assert len(fake.calls()) == before  # no third attempt
    assert [p.name for p in (raw / "_archive" / "current").iterdir()] == [
        "seed1000_rep0.1.json"
    ]


def test_a_failed_probe_starts_nothing(fake, tmp_path, capsys):
    """m2."""
    fake.set(probe_fails=True)
    raw = tmp_path / "raw"
    assert _run(fake, raw, "--arms", "current", "--seeds", "1000") == 1
    assert "usage limit" in capsys.readouterr().err
    assert not fake.calls() and not _records(raw)


async def test_service_aclose_drains_background_writes_and_closes_sqlite(tmp_path):
    """Regression guard for Linux CI TemporaryDirectory cleanup race:
    MemoryStore / AgentState background tasks writing to tmp must finish and the
    SQLite connection must close cleanly before TemporaryDirectory tears down.
    """
    import sqlite3

    from evals.brainbench.adapters import build_cognitive_service

    run_dir = tmp_path / "slice4-run"
    service = build_cognitive_service("architecture_only", run_dir)
    wrote: list[bool] = []

    async def delayed_write():
        await asyncio.sleep(0.02)
        (run_dir / "late-journal.tmp").write_text("flushed")
        wrote.append(True)

    task = asyncio.create_task(delayed_write())
    service.memory_store._background_tasks.add(task)
    await service.aclose(timeout=5.0)
    assert wrote == [True]
    assert task.done()
    # SQLite connection must be closed so rmtree cannot race open WAL handles.
    with pytest.raises(sqlite3.ProgrammingError):
        service.memory_store.pool.connection.conn.execute("SELECT 1")
