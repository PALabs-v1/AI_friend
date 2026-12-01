"""Run the Brain V4 slice 4 baseline and comparison through the local Claude
Code CLI.

Design: `docs/brain-v4/prereg/slice-04.md` and `slice-04-seeds.md`. How to run
it, and its limits: `docs/brain-v4/results/slice-04/baseline/HARNESS.md`.
There is no hosted API path.

`run` starts one process per (arm, seed, repeat). It makes real model calls,
so it refuses to start without `--allow-model-calls`, which needs the owner's
go-ahead (D-075). `summarize` makes none.

From backend/:
  python -m evals.brainbench.baseline.slice4_baseline run --allow-model-calls \
      --concurrency 4
  python -m evals.brainbench.baseline.slice4_baseline summarize --out DIR
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from evals.brainbench.baseline import slice4_codex
from evals.brainbench.baseline import slice4_env as design
from evals.brainbench.baseline.slice4_client import LIMIT_RE
from evals.brainbench.baseline.slice4_run import EXIT_STOPPED
from evals.brainbench.baseline.slice4_summary import (
    load_record,
    mismatched_fields,
    run_path,
    summarize,
)

BACKEND = Path(__file__).resolve().parents[3]
REPO = BACKEND.parent
# The code a run executes. A change under any of these starts a new data set.
CODE_PATHS = ("backend/app", "backend/evals", "backend/crates")
DEFAULT_RAW = "/tmp/slice4-baseline/raw"
HEARTBEAT_SECONDS = 120.0
EXIT_COMPLETE, EXIT_PROBLEM = 0, 1
RUN_MODULE = "evals.brainbench.baseline.slice4_run"


class Refused(Exception):
    """The job must not start or continue."""


def _git(*args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(REPO), *args], capture_output=True, text=True, check=True
    ).stdout.strip()


def code_tree(allow_dirty: bool) -> str:
    dirty = _git("status", "--porcelain", "--", *CODE_PATHS)
    if dirty and not allow_dirty:
        raise Refused(f"uncommitted changes in the code under test:\n{dirty}")
    trees = [_git("rev-parse", f"HEAD:{path}")[:12] for path in CODE_PATHS]
    return "-".join(trees) + ("+dirty" if dirty else "")


class ProgressLog:
    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)

    def write(self, message: str) -> None:
        stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        line = f"{stamp} slice4-baseline {message}"
        with self.path.open("a") as handle:
            handle.write(line + "\n")
        print(line, flush=True)


@contextlib.contextmanager
def run_lock(raw: Path):
    """Two jobs writing one data set would corrupt it."""
    raw.mkdir(parents=True, exist_ok=True)
    lock = raw / "job.lock"
    try:
        handle = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        try:
            os.kill(int(lock.read_text()), 0)
        except (ValueError, ProcessLookupError):
            lock.unlink()  # the job that held it is gone
            handle = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        else:
            raise Refused(f"another job is using {raw} (see {lock})") from None
    os.write(handle, str(os.getpid()).encode())
    os.close(handle)
    try:
        yield
    finally:
        lock.unlink(missing_ok=True)


def provenance_probe(executable: str, env: dict[str, str]) -> dict[str, Any]:
    """One CLI call that reports the model ids and CLI version. Raises if the
    CLI cannot serve the approved model. Not counted as an experiment call.
    """

    def cli(*args: str) -> subprocess.CompletedProcess[str]:
        with tempfile.TemporaryDirectory(prefix="slice4-probe-") as cwd:
            return subprocess.run(
                [executable, *args],
                capture_output=True,
                text=True,
                timeout=180,
                cwd=cwd,
                env=env,
                check=False,
            )

    version = cli("--version").stdout.strip()
    proc = cli(
        "--print",
        "--no-session-persistence",
        "--tools",
        "",
        "--model",
        design.MODEL,
        "--output-format",
        "json",
        "Reply with the single word ok.",
    )
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError:
        data = {}
    reported = sorted((data.get("modelUsage") or {}).keys())
    if proc.returncode != 0 or data.get("is_error") or design.MODEL not in reported:
        text = f"{proc.stdout}\n{proc.stderr}"
        kind = "usage limit" if LIMIT_RE.search(text) else "probe failed"
        raise Refused(
            f"{kind}: exit {proc.returncode}, models reported {reported}: "
            f"{text.strip()[:400]}"
        )
    return {
        "time_utc": datetime.now(UTC).isoformat(),
        "cli_version": version,
        "models_reported": reported,
    }


def codex_probe(executable: str, env: dict[str, str]) -> dict[str, Any]:
    """Check the Codex setup, then make one call that must come back as a plain
    reply. Codex does not report which model served it.
    """
    model = design.PROVIDER_MODELS["codex"]
    client = slice4_codex.CodexClient(model, executable=executable, env=env)
    try:
        setup = slice4_codex.preflight(executable, env)
        command = client.command()
        proc = subprocess.run(
            command,
            input=slice4_codex.PROBE_PROMPT,
            capture_output=True,
            text=True,
            timeout=180,
            cwd=client._workspace() / "cwd",
            env=env,
            check=False,
        )
    except slice4_codex.CodexRefused as exc:
        raise Refused(str(exc)) from None
    finally:
        client.discard()
    events = slice4_codex.read_events(proc.stdout)
    if events["foreign_items"]:
        raise Refused(f"the probe reply used tools: {events['foreign_items']}")
    if proc.returncode != 0 or events["failed"] or not events["completed"]:
        text = f"{events['failed']}\n{proc.stdout}\n{proc.stderr}"
        kind = "usage limit" if LIMIT_RE.search(text) else "probe failed"
        raise Refused(f"{kind}: exit {proc.returncode}: {text.strip()[-500:]}")
    return {
        "time_utc": datetime.now(UTC).isoformat(),
        "cli_version": setup["cli_version"],
        "model_requested": model,
        "models_reported": [],
        "warnings": events["notices"] + events["warnings"],
    }


def child_identity(arm: str, empty_env: Path) -> str:
    """The settings fingerprint a run of this arm will have. No model call."""
    proc = subprocess.run(
        [sys.executable, "-m", RUN_MODULE, "--arm", arm, "--identity"],
        capture_output=True,
        text=True,
        cwd=BACKEND,
        env=design.pinned_env(arm, empty_env),
        check=False,
    )
    if proc.returncode != 0:
        raise Refused(f"arm {arm}: {proc.stderr.strip()[-600:]}")
    return json.loads(proc.stdout.strip().splitlines()[-1])["settings_fingerprint"]


def update_manifest(
    raw: Path,
    arms: list[str],
    shape: dict[str, Any],
    identities: dict[str, dict[str, str]],
) -> dict[str, Any]:
    """Create or extend the data set's manifest, refusing anything that would
    mix runs of different designs, code, settings or CLI versions.
    """
    path = raw / "manifest.json"
    if path.exists():
        manifest = json.loads(path.read_text())
        if manifest["design"] != shape:
            raise Refused(
                f"{raw} holds a different design {manifest['design']}; asked for "
                f"{shape}. Use another --raw directory."
            )
    else:
        manifest = {"design": shape, "arms": {}, "probes": []}
    for arm in arms:
        before = manifest["arms"].get(arm)
        if before is not None and before != identities[arm]:
            changed = sorted(k for k in before if before[k] != identities[arm].get(k))
            raise Refused(
                f"arm {arm} already has runs with a different {changed}. Use "
                "another --raw directory; runs are never mixed."
            )
        manifest["arms"][arm] = identities[arm]
    return manifest


def archive(raw: Path, job: tuple[str, int, int]) -> None:
    """Move an unusable record aside before its run is repeated, so that every
    repeat stays visible and counted.
    """
    source = run_path(raw, *job)
    if not source.exists():
        return
    folder = raw / "_archive" / job[0]
    folder.mkdir(parents=True, exist_ok=True)
    number = len(list(folder.glob(f"{source.stem}.*.json"))) + 1
    os.replace(source, folder / f"{source.stem}.{number}.json")


def invalid_before(raw: Path, job: tuple[str, int, int]) -> bool:
    """True when an earlier, archived attempt at this run was invalid."""
    arm, seed, repeat = job
    folder = raw / "_archive" / arm
    return any(
        load_record(path)[1] == "invalid"
        for path in folder.glob(f"seed{seed}_rep{repeat}.*.json")
    )


def plan_jobs(
    raw: Path, jobs: list[tuple[str, int, int]], rerun_invalid: bool
) -> list[tuple[str, int, int]]:
    """The jobs still to run. A finished run is kept. An aborted, failed,
    unreadable or missing one runs again. An invalid one runs again only when
    asked, because repeating it is a retry of the whole run.
    """
    if rerun_invalid:
        twice = [
            j
            for j in jobs
            if load_record(run_path(raw, *j))[1] == "invalid" and invalid_before(raw, j)
        ]
        if twice:
            raise Refused(
                f"these runs were invalid twice: {twice}. D-085 allows one rerun; "
                "ask the owner."
            )
    keep = {"ok"} if rerun_invalid else {"ok", "invalid"}
    return [j for j in jobs if load_record(run_path(raw, *j))[1] not in keep]


def refuse_foreign_runs(
    raw: Path,
    jobs: list[tuple[str, int, int]],
    identities: dict[str, dict[str, str]],
) -> None:
    """The manifest alone cannot catch a run file that was copied in, or left
    behind when the manifest was removed, so each kept run is checked too.
    """
    for job in jobs:
        record, state = load_record(run_path(raw, *job))
        if state not in ("ok", "invalid"):
            continue
        fields = mismatched_fields(record, identities[job[0]])
        if fields:
            raise Refused(
                f"{run_path(raw, *job)} does not come from this data set: it has "
                f"a different {fields}. Use another --raw directory."
            )


def read_progress(path: Path) -> dict[str, int]:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {"turn": 0, "attempts": 0, "failed_attempts": 0}


class Job:
    def __init__(
        self,
        args: argparse.Namespace,
        todo,
        empty_env: Path,
        tree: str,
        cli_version: str,
    ):
        self.args, self.todo = args, todo
        self.raw = Path(args.raw)
        self.empty_env, self.tree = empty_env, tree
        self.cli_version = cli_version
        self.log = ProgressLog(Path(args.progress or self.raw.parent / "progress.log"))
        self.running: dict[tuple[str, int, int], asyncio.subprocess.Process] = {}
        self.stopped: str | None = None
        self.done = self.invalid = self.failed = 0
        self.attempts = self.failed_attempts = 0
        self.turns_per_run = args.max_turns or args.turns
        self.started = time.monotonic()

    def progress_path(self, job) -> Path:
        return self.raw / "_progress" / f"{job[0]}_seed{job[1]}_rep{job[2]}.json"

    def status_line(self) -> str:
        live = [read_progress(self.progress_path(j)) for j in self.running]
        turns = self.done * self.turns_per_run + sum(
            max(p["turn"] - 1, 0) for p in live
        )
        total = len(self.todo) * self.turns_per_run
        elapsed = (time.monotonic() - self.started) / 60
        eta = f"{elapsed / turns * (total - turns):.0f}m" if turns else "unknown"
        return (
            f"{100 * turns / total if total else 100:.0f}% runs={self.done}/"
            f"{len(self.todo)} turns={turns}/{total} "
            f"attempts={self.attempts + sum(p['attempts'] for p in live)} "
            f"failed_attempts="
            f"{self.failed_attempts + sum(p['failed_attempts'] for p in live)} "
            f"invalid_runs={self.invalid} failed_runs={self.failed} "
            f"elapsed={elapsed:.1f}m eta={eta}"
        )

    async def heartbeat(self) -> None:
        while True:
            await asyncio.sleep(HEARTBEAT_SECONDS)
            self.log.write(f"heartbeat {self.status_line()}")

    @staticmethod
    def kill(process: asyncio.subprocess.Process) -> None:
        # Each run leads its own process group, so this also ends the CLI
        # processes it started.
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signal.SIGKILL)

    def stop(self, reason: str) -> None:
        if self.stopped is None:
            self.stopped = reason
            self.log.write(f"STOPPING: {reason}")
            for process in list(self.running.values()):
                if process.returncode is None:
                    self.kill(process)

    async def run_job(self, job: tuple[str, int, int]) -> None:
        arm, seed, repeat = job
        archive(self.raw, job)
        out, progress = run_path(self.raw, *job), self.progress_path(job)
        progress.unlink(missing_ok=True)
        log_path = self.raw / "_logs" / f"{arm}_seed{seed}_rep{repeat}.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        command = [
            sys.executable, "-m", RUN_MODULE,
            "--arm", arm, "--seed", str(seed), "--repeat", str(repeat),
            "--turns", str(self.args.turns), "--out", str(out.resolve()),
            "--progress-file", str(progress.resolve()),
            "--code-revision", self.tree,
            "--cli-version", self.cli_version,
            "--provider", self.args.provider,
            "--cli-executable", self.args.cli_executable,
            "--call-timeout", str(self.args.call_timeout),
            "--retry-delays", self.args.retry_delays,
        ]  # fmt: skip
        if self.args.max_turns is not None:
            command += ["--max-turns", str(self.args.max_turns)]
        with log_path.open("ab") as log_file:
            process = await asyncio.create_subprocess_exec(
                *command,
                cwd=BACKEND,
                env=design.pinned_env(arm, self.empty_env),
                stdout=log_file,
                stderr=log_file,
                start_new_session=True,
            )
            self.running[job] = process
            if self.stopped:  # the stop came while this run was starting
                self.kill(process)
            try:
                code = await process.wait()
            finally:
                self.kill(process)  # nothing it started may outlive it
                self.running.pop(job, None)

        record, state = load_record(out)
        if record is None:
            # Killed or crashed before writing. Keep the calls it made visible.
            spent = read_progress(progress)
            state = "aborted" if self.stopped else "failed"
            record = {
                "arm": arm, "seed": seed, "repeat": repeat, "status": state,
                "stop_reason": self.stopped or f"run process exited {code}",
                "attempts_before_stop": spent["attempts"],
                "n_turns_replayed": 0, "calls": [], "outcomes": [],
            }  # fmt: skip
            design.atomic_write_json(out, record)
        calls = record.get("calls", [])
        self.attempts += len(calls) or record.get("attempts_before_stop", 0)
        self.failed_attempts += sum(c["failed"] for c in calls)
        self.log.write(
            f"run-end {arm} seed={seed} rep={repeat} status={state} "
            f"attempts={len(calls)}"
        )
        if self.stopped:
            return
        if code == EXIT_STOPPED:
            detail = record.get("stop_detail", "").strip().replace("\n", " ")
            self.stop(f"{record.get('stop_reason')}: {detail[:300]}")
            return
        if state not in ("ok", "invalid"):
            self.failed += 1
            tail = log_path.read_text(errors="replace")[-800:]
            self.stop(
                f"a run {state} (a harness or code fault would repeat in every "
                f"run): {record.get('error') or tail}"
            )
            return
        self.done += 1
        if state == "invalid" and invalid_before(self.raw, job):
            self.invalid += 1
            self.stop(
                f"run {job} is invalid for the second time; ask the owner (D-085)"
            )
            return
        if state == "invalid":
            self.invalid += 1
            if self.invalid > self.args.max_invalid_runs:
                self.stop(
                    f"{self.invalid} runs are invalid, above --max-invalid-runs "
                    f"{self.args.max_invalid_runs}; find out why before spending "
                    "more calls"
                )
        self.log.write(f"progress {self.status_line()}")

    async def run(self) -> int:
        queue = list(self.todo)

        async def worker() -> None:
            while queue and self.stopped is None:
                await self.run_job(queue.pop(0))

        beat = asyncio.create_task(self.heartbeat())
        # Each run has its own process group, so only this job can end them. A
        # handler is needed even for SIGINT: a `nohup ... &` job ignores it.
        loop = asyncio.get_running_loop()
        signals = (signal.SIGINT, signal.SIGTERM)
        for number in signals:
            loop.add_signal_handler(
                number, self.stop, f"the job received {number.name}"
            )
        try:
            await asyncio.gather(*(worker() for _ in range(self.args.concurrency)))
        finally:
            beat.cancel()
            for number in signals:
                loop.remove_signal_handler(number)
            for process in list(self.running.values()):
                self.kill(process)
        self.log.write(
            f"{'stopped' if self.stopped else 'finished'} {self.status_line()}"
        )
        if self.stopped:
            return EXIT_STOPPED
        return EXIT_COMPLETE


async def cmd_run(args: argparse.Namespace) -> int:
    if not args.allow_model_calls:
        raise Refused(
            "run makes real model calls. It needs the owner's go-ahead (D-075), "
            "then --allow-model-calls."
        )
    arms = args.arms.split(",")
    unknown = sorted(set(arms) - set(design.ARM_FLAGS))
    if unknown:
        raise Refused(f"unknown arms: {unknown}")
    seeds = [int(s) for s in args.seeds.split(",")]
    for seed in seeds:
        design.seed_archetype(seed)  # raises on an unregistered seed
    if args.concurrency < 1:
        raise Refused("--concurrency must be at least 1")

    args.cli_executable = args.cli_executable or args.provider
    raw = Path(args.raw)
    tree = code_tree(args.allow_dirty)
    with run_lock(raw), tempfile.TemporaryDirectory(prefix="slice4-env-") as tmp:
        empty_env = Path(tmp) / "empty.env"
        empty_env.touch()
        fingerprints = {arm: child_identity(arm, empty_env) for arm in arms}
        probe_env = design.pinned_env(arms[0], empty_env)
        if args.provider == "codex":
            probe = codex_probe(args.cli_executable, probe_env)
        else:
            probe = provenance_probe(args.cli_executable, probe_env)
        identities = {
            arm: {
                "settings_fingerprint": fingerprints[arm],
                "code_tree": tree,
                "model": design.PROVIDER_MODELS[args.provider],
                "cli_version": probe["cli_version"],
                "embedder": design.EMBEDDER_ID,
            }
            for arm in arms
        }
        shape = {
            "seeds": seeds,
            "repeats": args.repeats,
            "turns": args.turns,
            "max_turns": args.max_turns,
        }
        manifest = update_manifest(raw, arms, shape, identities)
        manifest["probes"].append(probe)
        jobs = [
            (arm, seed, repeat)
            for repeat in range(args.repeats)
            for seed in seeds
            for arm in arms
        ]
        refuse_foreign_runs(raw, jobs, identities)
        design.atomic_write_json(raw / "manifest.json", manifest)
        todo = plan_jobs(raw, jobs, args.rerun_invalid)
        job = Job(args, todo, empty_env, tree, probe["cli_version"])
        job.log.write(
            f"start runs={len(todo)} (of {len(jobs)}) concurrency={args.concurrency} "
            f"turns={args.max_turns or args.turns} raw={raw}"
        )
        print(f"follow: tail -f {job.log.path}", flush=True)
        return await job.run()


def cmd_summarize(args: argparse.Namespace) -> int:
    summary = summarize(Path(args.raw))
    if args.out:
        design.atomic_write_json(Path(args.out) / "summary.json", summary)
    print(json.dumps(summary, indent=2))
    return EXIT_COMPLETE


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = ap.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run")
    run.add_argument("--allow-model-calls", action="store_true")
    run.add_argument("--arms", default="current,shuffled")
    run.add_argument("--seeds", default=",".join(map(str, design.DEFAULT_SEEDS)))
    run.add_argument("--repeats", type=int, default=design.DESIGN_REPEATS)
    run.add_argument("--turns", type=int, default=design.DESIGN_TURNS)
    run.add_argument("--max-turns", type=int, help="smoke only: first N turns")
    run.add_argument("--concurrency", type=int, default=1)
    run.add_argument("--raw", default=DEFAULT_RAW)
    run.add_argument("--progress", help="default: progress.log beside --raw")
    run.add_argument("--rerun-invalid", action="store_true")
    run.add_argument("--max-invalid-runs", type=int, default=2)
    run.add_argument(
        "--provider", default="claude", choices=sorted(design.PROVIDER_MODELS)
    )
    run.add_argument("--cli-executable", help="default: the provider's CLI name")
    run.add_argument("--call-timeout", type=float, default=120.0)
    run.add_argument("--retry-delays", default="2,5")
    run.add_argument(
        "--allow-dirty", action="store_true", help="tests only; marks the data set"
    )
    summary = sub.add_parser("summarize")
    summary.add_argument("--raw", default=DEFAULT_RAW)
    summary.add_argument("--out")
    return ap


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        if args.command == "run":
            return asyncio.run(cmd_run(args))
        return cmd_summarize(args)
    except Refused as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return EXIT_PROBLEM


if __name__ == "__main__":
    sys.exit(main())
