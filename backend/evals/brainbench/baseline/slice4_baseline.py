"""Model-backed baseline for Brain V4 slice 4 (`docs/brain-v4/prereg/slice-04-seeds.md`).

Runs the CURRENT arm (AFFECT_USER_INPUT_ENABLED off) and its SHUFFLED control
through `run_affect_suite` with the local Claude Code client. Every model call
goes through `ClaudeCodeClient` (the local `claude` CLI); there is no HTTP API
path here. One raw JSON per (arm, seed, repeat) is written to --raw; a second
subcommand summarises them.

Run (from backend/):
  python -m evals.brainbench.baseline.slice4_baseline run --arms current,shuffled \
      --seeds 1000,1001,1002,1003,1004 --repeats 5 --turns 60 --raw /tmp/slice4-baseline/raw
  python -m evals.brainbench.baseline.slice4_baseline summarize --raw /tmp/slice4-baseline/raw --out DIR
"""

from __future__ import annotations

import argparse
import asyncio
import dataclasses
import itertools
import json
import logging
import random
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

from app.config import Config
from app.llm.claude_code_client import ClaudeCodeClient
from evals.brainbench.adapters import build_cognitive_service
from evals.brainbench.affect_suite import (
    run_affect_suite,
    user_valence_reaches_mood,
)
from evals.brainbench.stats import SuiteOutcome
from evals.lifesim.generate import build
from evals.lifesim.personas import PANEL

MODEL = "claude-opus-5-5"
SHUFFLE_BASE = 20261030
SYSTEM2_TIMEOUT = 120.0
ERROR_SENTINELS = (
    "Error generating response.",
    "I'm having trouble thinking right now",
)
HEARTBEAT_SECONDS = 120.0
DEFAULT_SEEDS = (1000, 1001, 1002, 1003, 1004)


def seed_archetype(seed: int) -> str:
    return PANEL[DEFAULT_SEEDS.index(seed) if seed in DEFAULT_SEEDS else 0]


def shuffled_indices(seed: int, n: int) -> list[int]:
    idx = list(range(n))
    random.Random(SHUFFLE_BASE + seed).shuffle(idx)
    return idx


class ProgressLog:
    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)

    def write(self, msg: str) -> None:
        line = (
            f"{datetime.now(UTC).strftime('%Y-%m-%dT%H:%M:%SZ')} slice4-baseline {msg}"
        )
        with self.path.open("a") as fh:
            fh.write(line + "\n")
        print(line, flush=True)


class CountingClient:
    """Wraps the real `ClaudeCodeClient`; delegates every call and logs it.

    Provenance per call: kind, role, requested model, temperature (not settable),
    seed, repeat, duration, outcome. Nothing is retried.
    """

    def __init__(self, inner: ClaudeCodeClient, tag: dict[str, Any]) -> None:
        self.inner = inner
        self.tag = tag
        self.calls: list[dict[str, Any]] = []
        self.turn_marker = 0

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)

    def _record(
        self, kind, role, prompt, system, t0, out, error=None, caller_model=None
    ) -> None:
        failed = error is not None or any(s in (out or "") for s in ERROR_SENTINELS)
        self.calls.append(
            {
                "kind": kind,
                "role": str(getattr(role, "value", role)) if role is not None else None,
                "model_requested": self.inner.model,
                "model_asked_by_caller_overridden": caller_model,
                "temperature": "not_settable_cli_default",
                "seed": self.tag["seed"],
                "repeat": self.tag["repeat"],
                "arm": self.tag["arm"],
                "turn_index": self.turn_marker,
                "seconds": round(time.monotonic() - t0, 3),
                "prompt_chars": len(prompt),
                "system_chars": len(system or ""),
                "out_chars": len(out or ""),
                "failed": failed,
                "error": error,
            }
        )
        if failed:
            # Diagnostic only: keep the failing prompt so the failure can be replayed.
            self.calls[-1]["failed_prompt"] = prompt
            self.calls[-1]["failed_system"] = system

    async def generate(
        self, prompt, system=None, model=None, options_override=None, role=None
    ):
        t0 = time.monotonic()
        try:
            # Pipeline roles ask for Ollama model names (e.g. llama3.2:3b), which the
            # CLI rejects. Every role is pinned to the one frontier model.
            out = await self.inner.generate(
                prompt,
                system=system,
                model=self.inner.model,
                options_override=options_override,
                role=role,
            )
        except Exception as exc:  # recorded, then re-raised: no silent swallow
            self._record("generate", role, prompt, system, t0, "", repr(exc), model)
            raise
        self._record("generate", role, prompt, system, t0, out, None, model)
        return out

    async def generate_stream(
        self, prompt, system=None, model=None, options_override=None, role=None
    ):
        t0 = time.monotonic()
        parts: list[str] = []
        try:
            async for chunk in self.inner.generate_stream(
                prompt,
                system=system,
                model=self.inner.model,
                options_override=options_override,
                role=role,
            ):
                parts.append(chunk)
                yield chunk
        except Exception as exc:
            self._record(
                "generate_stream",
                role,
                prompt,
                system,
                t0,
                "".join(parts),
                repr(exc),
                model,
            )
            raise
        self._record(
            "generate_stream", role, prompt, system, t0, "".join(parts), None, model
        )


def provenance_probe() -> dict[str, Any]:
    """One CLI call with --output-format json to read the model id the CLI reports."""
    t0 = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="slice4-probe-") as cwd:
        proc = subprocess.run(
            [
                Config.CLAUDE_CODE_EXECUTABLE,
                "--print",
                "--no-session-persistence",
                "--tools",
                "",
                "--model",
                MODEL,
                "--output-format",
                "json",
                "Reply with the single word ok.",
            ],
            capture_output=True,
            text=True,
            timeout=180,
            cwd=cwd,
            check=False,
        )
    info: dict[str, Any] = {"model_requested": MODEL, "returncode": proc.returncode}
    try:
        data = json.loads(proc.stdout)
        info["model_reported"] = sorted((data.get("modelUsage") or {}).keys())
        info["is_error"] = data.get("is_error")
    except json.JSONDecodeError:
        info["model_reported"] = []
        info["stdout_head"] = proc.stdout[:200]
    ver = subprocess.run(
        [Config.CLAUDE_CODE_EXECUTABLE, "--version"],
        capture_output=True,
        text=True,
        check=False,
    )
    info["cli_version"] = ver.stdout.strip()
    info["probe_seconds"] = round(time.monotonic() - t0, 2)
    info["note"] = (
        "provenance probe, not an experiment call; not counted in call totals"
    )
    return info


async def one_run(
    arm: str, seed: int, repeat: int, n_turns: int, max_turns: int | None
) -> dict[str, Any]:
    archetype = seed_archetype(seed)
    sim, turns, annotations, _probes, _answers = build(seed, archetype, f"{n_turns}t")
    if arm == "shuffled":
        idx = shuffled_indices(seed, len(turns))
        texts = [turns[i].text for i in idx]
        turns = [
            dataclasses.replace(t, text=txt)
            for t, txt in zip(turns, texts, strict=True)
        ]
    elif arm != "current":
        raise ValueError(f"arm {arm!r} is not part of the baseline")
    if max_turns is not None:
        turns, annotations = turns[:max_turns], annotations[:max_turns]

    tag = {"arm": arm, "seed": seed, "repeat": repeat}
    client = CountingClient(ClaudeCodeClient(model=MODEL), tag)
    started = time.monotonic()
    record: dict[str, Any] = {
        "arm": arm,
        "seed": seed,
        "repeat": repeat,
        "archetype": archetype,
        "n_turns_requested": n_turns,
        "n_turns_replayed": len(turns),
        "flag_AFFECT_USER_INPUT_ENABLED": bool(Config.AFFECT_USER_INPUT_ENABLED),
        "started_utc": datetime.now(UTC).isoformat(),
    }
    with tempfile.TemporaryDirectory(prefix="slice4-run-") as tmp:
        with (
            patch.object(Config, "OLLAMA_URL", "http://127.0.0.1:9"),
            patch("app.cognitive.identity.find_persona_file", return_value=None),
        ):
            service = build_cognitive_service(
                "llm_augmented", Path(tmp), llm_service=client
            )
            try:
                outcomes = await _replay(sim, turns, annotations, service, client, seed)
                record["status"] = "ok"
            except Exception as exc:
                outcomes = []
                record["status"] = "failed"
                record["error"] = repr(exc)
            # Let background learning tasks finish so their calls are counted.
            late = getattr(service.cognitive, "last_reflection_task", None)
            if late is not None and not late.done():
                try:
                    await asyncio.wait_for(late, timeout=120)
                except Exception as exc:
                    record["late_task_error"] = repr(exc)
        await client.inner.close()
    record["seconds"] = round(time.monotonic() - started, 2)
    record["finished_utc"] = datetime.now(UTC).isoformat()
    record["outcomes"] = [
        {
            "turn_id": o.probe_key,
            "valence_delta": o.metrics["valence_delta"],
            "oracle_user_valence": o.metrics["oracle_user_valence"],
            "system2_completed": o.metrics["system2_completed"],
        }
        for o in outcomes
    ]
    record["calls"] = client.calls
    return record


async def _replay(sim, turns, annotations, service, client, seed) -> list[SuiteOutcome]:
    simulation = (sim, turns, annotations, [], [])
    # Tag each call with the turn it belongs to: wrap process_event's turn counter.
    cog = service.cognitive
    original = cog.process_event

    async def tagged(raw_event):
        client.turn_marker += 1
        async for out in original(raw_event):
            yield out

    cog.process_event = tagged  # harness-local; product code untouched
    return await run_affect_suite(
        simulation,
        service,
        persona_seed=seed,
        progress_every=10,
        system2_timeout=SYSTEM2_TIMEOUT,
    )


def run_path(raw: Path, arm: str, seed: int, repeat: int) -> Path:
    return raw / arm / f"seed{seed}_rep{repeat}.json"


async def cmd_run(args: argparse.Namespace) -> int:
    raw = Path(args.raw)
    log = ProgressLog(Path(args.progress))
    arms = args.arms.split(",")
    seeds = [int(s) for s in args.seeds.split(",")]
    jobs = [
        (arm, seed, rep)
        for rep in range(args.repeats)
        for seed in seeds
        for arm in arms
    ]
    jobs = [j for j in jobs if not run_path(raw, *j).exists()]
    prov_path = raw / "provenance.json"
    if not prov_path.exists():
        raw.mkdir(parents=True, exist_ok=True)
        prov = provenance_probe()
        prov_path.write_text(json.dumps(prov, indent=2))
        log.write(f"provenance {json.dumps(prov)}")
    total = len(jobs)
    state = {"done": 0, "calls": 0, "failed_calls": 0, "failed_runs": 0}
    t0 = time.monotonic()
    log.write(
        f"start jobs={total} concurrency={args.concurrency} turns={args.turns} max_turns={args.max_turns}"
    )

    async def heartbeat() -> None:
        while True:
            await asyncio.sleep(HEARTBEAT_SECONDS)
            el = time.monotonic() - t0
            pct = 100.0 * state["done"] / total if total else 100.0
            eta = (
                (el / state["done"] * (total - state["done"]))
                if state["done"]
                else float("nan")
            )
            log.write(
                f"heartbeat {pct:.0f}% runs={state['done']}/{total} calls={state['calls']} "
                f"failed_calls={state['failed_calls']} failed_runs={state['failed_runs']} "
                f"elapsed={el / 60:.1f}m eta={eta / 60:.1f}m"
            )

    hb = asyncio.create_task(heartbeat())
    sem = asyncio.Semaphore(args.concurrency)

    async def worker(job: tuple[str, int, int]) -> None:
        arm, seed, rep = job
        async with sem:
            rec = await one_run(arm, seed, rep, args.turns, args.max_turns)
        p = run_path(raw, *job)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(rec))
        state["done"] += 1
        state["calls"] += len(rec["calls"])
        state["failed_calls"] += sum(c["failed"] for c in rec["calls"])
        state["failed_runs"] += rec["status"] != "ok"
        el = time.monotonic() - t0
        eta = el / state["done"] * (total - state["done"])
        log.write(
            f"run-done {arm} seed={seed} rep={rep} status={rec['status']} calls={len(rec['calls'])} "
            f"seconds={rec['seconds']} | {100.0 * state['done'] / total:.0f}% runs={state['done']}/{total} "
            f"calls={state['calls']} failed_calls={state['failed_calls']} eta={eta / 60:.1f}m"
        )

    try:
        await asyncio.gather(*(worker(j) for j in jobs))
    finally:
        hb.cancel()
    log.write(
        f"finished runs={state['done']}/{total} calls={state['calls']} failed_calls={state['failed_calls']} "
        f"failed_runs={state['failed_runs']} wall={(time.monotonic() - t0) / 60:.1f}m"
    )
    return 0


# ---------------------------------------------------------------- summarize


def _outcomes(
    rec: dict[str, Any], skip_turns: set[str] | None = None
) -> list[SuiteOutcome]:
    outs = []
    for o in rec["outcomes"]:
        if skip_turns and o["turn_id"] in skip_turns:
            continue
        outs.append(
            SuiteOutcome(
                probe_key=o["turn_id"],
                persona_seed=rec["seed"],
                suite="affect",
                categories=("affect",),
                metrics={
                    "valence_delta": o["valence_delta"],
                    "oracle_user_valence": o["oracle_user_valence"],
                    "system2_completed": o["system2_completed"],
                },
                mode="llm_augmented",
            )
        )
    return outs


def _delta(outs: list[SuiteOutcome]) -> dict[str, Any] | None:
    try:
        return user_valence_reaches_mood(outs)
    except ValueError:
        return None


def _flagged_turns(rec: dict[str, Any]) -> set[str]:
    ids = [o["turn_id"] for o in rec["outcomes"]]
    bad: set[str] = set()
    for c in rec["calls"]:
        if c["failed"] and 1 <= c["turn_index"] <= len(ids):
            bad.add(ids[c["turn_index"] - 1])
    for o in rec["outcomes"]:
        if o["system2_completed"] < 1.0:
            bad.add(o["turn_id"])
    return bad


def _band(values: list[float]) -> float | None:
    if len(values) < 2:
        return None
    return max(abs(a - b) for a, b in itertools.combinations(values, 2))


def summarize(raw: Path) -> dict[str, Any]:
    recs = [json.loads(p.read_text()) for p in sorted(raw.glob("*/seed*_rep*.json"))]
    prov = (
        json.loads((raw / "provenance.json").read_text())
        if (raw / "provenance.json").exists()
        else {}
    )
    out: dict[str, Any] = {"provenance": prov, "arms": {}}
    for arm in sorted({r["arm"] for r in recs}):
        arm_recs = [r for r in recs if r["arm"] == arm]
        seeds = sorted({r["seed"] for r in arm_recs})
        reps = sorted({r["repeat"] for r in arm_recs})
        per_seed: dict[str, Any] = {}
        for seed in seeds:
            rs = [r for r in arm_recs if r["seed"] == seed and r["status"] == "ok"]
            deltas = [d["cliffs_delta"] for r in rs if (d := _delta(_outcomes(r)))]
            per_seed[str(seed)] = {
                "n_runs_ok": len(rs),
                "deltas_by_repeat": [round(x, 4) for x in deltas],
                "mean_delta": round(sum(deltas) / len(deltas), 4) if deltas else None,
                "noise_band": None
                if _band(deltas) is None
                else round(_band(deltas), 4),
            }
        # pooled per repeat: all-turn and flagged-excluded
        pooled, pooled_clean, means = [], [], []
        for rep in reps:
            rs = [r for r in arm_recs if r["repeat"] == rep and r["status"] == "ok"]
            outs = [o for r in rs for o in _outcomes(r)]
            clean = [o for r in rs for o in _outcomes(r, _flagged_turns(r))]
            d, dc = _delta(outs), _delta(clean)
            if d:
                pooled.append(d["cliffs_delta"])
                means.append(
                    (
                        d["positive_mean_delta"],
                        d["negative_mean_delta"],
                        d["n_positive"],
                        d["n_negative"],
                    )
                )
            if dc:
                pooled_clean.append(dc["cliffs_delta"])
        calls = [c for r in arm_recs for c in r["calls"]]
        out["arms"][arm] = {
            "runs": len(arm_recs),
            "runs_ok": sum(r["status"] == "ok" for r in arm_recs),
            "runs_failed": [
                {"seed": r["seed"], "repeat": r["repeat"], "error": r.get("error")}
                for r in arm_recs
                if r["status"] != "ok"
            ],
            "pooled_delta_by_repeat": [round(x, 4) for x in pooled],
            "pooled_delta_mean": round(sum(pooled) / len(pooled), 4)
            if pooled
            else None,
            "pooled_noise_band": None
            if _band(pooled) is None
            else round(_band(pooled), 4),
            "pooled_delta_excluding_flagged_turns_by_repeat": [
                round(x, 4) for x in pooled_clean
            ],
            "pooled_noise_band_excluding_flagged_turns": None
            if _band(pooled_clean) is None
            else round(_band(pooled_clean), 4),
            "pos_neg_mean_valence_delta_by_repeat": [
                {
                    "positive_mean": round(a, 5),
                    "negative_mean": round(b, 5),
                    "n_pos": c,
                    "n_neg": d,
                }
                for a, b, c, d in means
            ],
            "per_seed": per_seed,
            "model_calls": len(calls),
            "failed_calls": sum(c["failed"] for c in calls),
            "calls_by_role_kind": _group(calls),
            "turns_replayed": sum(r["n_turns_replayed"] for r in arm_recs),
            "turns_flagged": sum(
                len(_flagged_turns(r)) for r in arm_recs if r["status"] == "ok"
            ),
            "turns_system2_incomplete": sum(
                o["system2_completed"] < 1.0 for r in arm_recs for o in r["outcomes"]
            ),
            "wall_seconds_sum_of_runs": round(sum(r["seconds"] for r in arm_recs), 1),
        }
    cur, shuf = out["arms"].get("current"), out["arms"].get("shuffled")
    if (
        cur
        and shuf
        and cur["pooled_delta_mean"] is not None
        and shuf["pooled_delta_mean"] is not None
    ):
        bands = [
            b
            for b in (cur["pooled_noise_band"], shuf["pooled_noise_band"])
            if b is not None
        ]
        out["comparison"] = {
            "current_minus_shuffled_mean_delta": round(
                cur["pooled_delta_mean"] - shuf["pooled_delta_mean"], 4
            ),
            "larger_noise_band": max(bands) if bands else None,
            "void_threshold": 0.165,
            "void_triggered": bool(bands) and max(bands) > 0.165,
        }
    return out


def _group(calls: list[dict[str, Any]]) -> dict[str, dict[str, float]]:
    g: dict[str, dict[str, float]] = {}
    for c in calls:
        k = f"{c['role']}|{c['kind']}"
        e = g.setdefault(k, {"n": 0, "failed": 0, "seconds": 0.0})
        e["n"] += 1
        e["failed"] += int(c["failed"])
        e["seconds"] = round(e["seconds"] + c["seconds"], 2)
    return g


def cmd_summarize(args: argparse.Namespace) -> int:
    summary = summarize(Path(args.raw))
    text = json.dumps(summary, indent=2)
    if args.out:
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        (out / "summary.json").write_text(text)
    print(text)
    return 0


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.WARNING)
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--arms", default="current,shuffled")
    r.add_argument("--seeds", default=",".join(map(str, DEFAULT_SEEDS)))
    r.add_argument("--repeats", type=int, default=5)
    r.add_argument("--turns", type=int, default=60)
    r.add_argument(
        "--max-turns",
        type=int,
        default=None,
        help="smoke only: replay the first N turns",
    )
    r.add_argument("--concurrency", type=int, default=1)
    r.add_argument("--raw", default="/tmp/slice4-baseline/raw")
    r.add_argument("--progress", default="/tmp/slice4-baseline/progress.log")
    s = sub.add_parser("summarize")
    s.add_argument("--raw", default="/tmp/slice4-baseline/raw")
    s.add_argument("--out", default=None)
    args = ap.parse_args(argv)
    if args.cmd == "run":
        return asyncio.run(cmd_run(args))
    return cmd_summarize(args)


if __name__ == "__main__":
    sys.exit(main())
