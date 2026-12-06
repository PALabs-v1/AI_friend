"""One slice 4 run (one arm, seed and repeat) in its own process.

A separate process per run keeps the patches below, the settings and the
suite's log watchers from reaching any other run. `slice4_baseline` starts
this module; it is not meant to be run by hand.

Exit code: 0 the run finished (`ok` or `invalid`), 75 it stopped on a usage
limit or repeated failures, 1 it crashed, 2 the settings are not pinned.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import dataclasses
import json
import logging
import sys
import tempfile
import time
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

from app.cognitive.appraisal import AppraisalEngine
from app.config import Config
from app.state.memory_store import MemoryStore
from evals.brainbench.adapters import build_cognitive_service
from evals.brainbench.affect_suite import run_affect_suite
from evals.brainbench.baseline import slice4_env as design
from evals.brainbench.baseline.slice4_client import (
    GENERATE_ERROR,
    MAX_RETRIES,
    GuardedClient,
)
from evals.lifesim.generate import build

EXIT_STOPPED = 75
EXIT_UNPINNED = 2
_APPRAISAL: ContextVar[dict[str, Any] | None] = ContextVar(
    "slice4_appraisal", default=None
)


class RunStopped(Exception):
    """The client stopped; no further turn may start."""


def track_appraisals(client: GuardedClient, log: list[dict[str, Any]]):
    """Record, per turn, whether the product's semantic appraisal applied a
    reading. A failed call or an unreadable reply returns the old mood without
    raising or logging, so this watches the step that applies a parsed reading.
    """
    original = AppraisalEngine.appraise_semantic_drift
    original_apply = AppraisalEngine._drift_pad_toward

    def apply(engine, data, current_pad):
        result = original_apply(engine, data, current_pad)
        entry = _APPRAISAL.get()
        if entry is not None and "goal_congruence" in data:
            entry["applied"] = True
        return result

    async def appraise(engine, user_utterance, llm_client, current_pad):
        entry = {
            "turn_index": client.turn_marker,
            "applied": False,
            "call_failed": False,
            "cancelled": False,
        }
        log.append(entry)

        class _Watched:
            async def generate(self, *args, **kwargs):
                reply = await llm_client.generate(*args, **kwargs)
                entry["call_failed"] = reply == GENERATE_ERROR
                return reply

        token = _APPRAISAL.set(entry)
        try:
            return await original(engine, user_utterance, _Watched(), current_pad)
        except asyncio.CancelledError:
            entry["cancelled"] = True
            raise
        finally:
            _APPRAISAL.reset(token)

    return (
        patch.object(AppraisalEngine, "appraise_semantic_drift", appraise),
        patch.object(AppraisalEngine, "_drift_pad_toward", apply),
    )


def invalid_reasons(log: list[dict[str, Any]], turns: int) -> list[dict[str, Any]]:
    """One entry for each turn whose appraisal never applied (D-055)."""
    bad = []
    for turn in range(1, turns + 1):
        entries = [e for e in log if e["turn_index"] == turn]
        if any(e["applied"] for e in entries):
            continue
        if not entries:
            reason = "appraisal_did_not_run"
        elif any(e["cancelled"] for e in entries):
            reason = "appraisal_cancelled"
        elif any(e["call_failed"] for e in entries):
            reason = "appraisal_call_failed_after_retries"
        else:
            reason = "appraisal_reply_unreadable"
        bad.append({"turn_index": turn, "reason": reason})
    return bad


def block_network(attempted: set[str]) -> None:
    """Refuse every IP connection this process tries, and note the address.

    Only the CLI child process talks to the model, so a run needs no network.
    Without this, a run would reach whatever happens to be listening on this
    machine (the memory store connects to Qdrant while it is being built), and
    would behave differently depending on it. The hook cannot be removed, so
    call this only in a run process.
    """

    def hook(event: str, args: tuple) -> None:
        if event == "socket.connect" and isinstance(args[1], tuple):
            attempted.add(f"{args[1][0]}:{args[1][1]}")
            raise ConnectionRefusedError("slice 4 run: the network is blocked")

    sys.addaudithook(hook)


def offline_patches():
    """No embedding service, no persona file and no biography from this disk."""

    async def embed(store, text):
        return design.stand_in_embedding(text, store.embedding_dimension)

    async def embed_many(store, texts):
        return [await embed(store, t) for t in texts]

    return (
        patch.object(MemoryStore, "get_embedding", embed),
        patch.object(MemoryStore, "get_embeddings", embed_many),
        patch.object(Config, "OLLAMA_URL", "http://127.0.0.1:9"),
        patch("app.cognitive.identity.find_persona_file", return_value=None),
        patch("app.cognitive.core.find_biography_file", return_value=None),
    )


async def run_once(args: argparse.Namespace) -> dict[str, Any]:
    archetype = design.seed_archetype(args.seed)
    sim, turns, annotations, _probes, _answers = build(
        args.seed, archetype, f"{args.turns}t"
    )
    if args.arm in design.SHUFFLED_ARMS:
        texts = [turns[i].text for i in design.shuffled_indices(args.seed, len(turns))]
        turns = [
            dataclasses.replace(t, text=txt)
            for t, txt in zip(turns, texts, strict=True)
        ]
    if args.max_turns is not None:
        turns, annotations = turns[: args.max_turns], annotations[: args.max_turns]

    delays = tuple(float(d) for d in args.retry_delays.split(","))
    model = design.PROVIDER_MODELS[args.provider]
    client = GuardedClient(
        model,
        {"arm": args.arm, "seed": args.seed, "repeat": args.repeat},
        executable=args.cli_executable,
        timeout=args.call_timeout,
        retry_delays=delays,
        provider=args.provider,
    )
    # The suite waits this long for a turn's appraisal, so it must cover every
    # attempt of one call.
    system2_timeout = (MAX_RETRIES + 1) * args.call_timeout + sum(delays) + 30
    appraisals: list[dict[str, Any]] = []
    record: dict[str, Any] = {
        **client.tag,
        "archetype": archetype,
        "n_turns_expected": len(turns),
        "n_turns_replayed": 0,
        "flags": {f: bool(getattr(Config, f)) for f in design.SLICE_FLAGS},
        "settings_fingerprint": design.settings_fingerprint(),
        "code_revision": args.code_revision,
        "cli_version": args.cli_version,
        "embedder": design.EMBEDDER_ID,
        "provider": args.provider,
        "model_requested": model,
        "started_utc": datetime.now(UTC).isoformat(),
    }
    outcomes, error = [], None
    started = time.monotonic()
    with tempfile.TemporaryDirectory(
        prefix="slice4-run-", ignore_cleanup_errors=True
    ) as tmp:
        with contextlib.ExitStack() as stack:
            for item in (*offline_patches(), *track_appraisals(client, appraisals)):
                stack.enter_context(item)
            service = build_cognitive_service(
                "llm_augmented", Path(tmp), llm_service=client
            )
            cognitive = service.cognitive
            process_event = cognitive.process_event

            async def tagged(raw_event):
                if client.stop_reason:
                    raise RunStopped(client.stop_reason)
                client.turn_marker += 1
                if args.progress_file:
                    design.atomic_write_json(
                        Path(args.progress_file),
                        {
                            "turn": client.turn_marker,
                            "attempts": len(client.calls),
                            "failed_attempts": sum(c["failed"] for c in client.calls),
                        },
                    )
                async for out in process_event(raw_event):
                    yield out

            cognitive.process_event = tagged  # this run only
            try:
                outcomes = await run_affect_suite(
                    (sim, turns, annotations, [], []),
                    service,
                    persona_seed=args.seed,
                    progress_every=10,
                    system2_timeout=system2_timeout,
                )
            except Exception as exc:
                error = repr(exc)
            finally:
                # Let a background reflection finish so its calls are counted,
                # then drain all background tasks and close SQLite handles
                # before TemporaryDirectory cleans up `tmp`.
                late = getattr(cognitive, "last_reflection_task", None)
                if late is not None and not late.done():
                    try:
                        await asyncio.wait_for(late, timeout=system2_timeout)
                    except Exception as exc:
                        record["late_task_error"] = repr(exc)
                await service.aclose(timeout=system2_timeout)
                await client.inner.close()

    record["seconds"] = round(time.monotonic() - started, 2)
    record["finished_utc"] = datetime.now(UTC).isoformat()
    record["n_turns_replayed"] = len(outcomes)
    record["calls"] = client.calls
    record["appraisals"] = appraisals
    record["outcomes"] = [
        {
            "turn_id": o.probe_key,
            "valence_delta": o.metrics["valence_delta"],
            "oracle_user_valence": o.metrics["oracle_user_valence"],
            # The suite's own flag, kept for reference. It can miss failures,
            # so scoring uses `invalid_turns` below instead.
            "suite_system2_completed": o.metrics["system2_completed"],
        }
        for o in outcomes
    ]
    record["invalid_turns"] = []
    if client.stop_reason:
        record["status"] = "aborted"
        record["stop_reason"] = client.stop_reason
        record["stop_detail"] = client.stop_detail
    elif error is not None or len(outcomes) != len(turns):
        record["status"] = "failed"
        record["error"] = error or "the suite returned too few turns"
    else:
        record["invalid_turns"] = invalid_reasons(appraisals, len(turns))
        record["status"] = "invalid" if record["invalid_turns"] else "ok"
    return record


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--arm", required=True, choices=sorted(design.ARM_FLAGS))
    ap.add_argument(
        "--identity",
        action="store_true",
        help="only check the pinned settings and print their fingerprint",
    )
    ap.add_argument("--seed", type=int)
    ap.add_argument("--repeat", type=int, default=0)
    ap.add_argument("--turns", type=int, default=design.DESIGN_TURNS)
    ap.add_argument("--max-turns", type=int, default=None)
    ap.add_argument("--out")
    ap.add_argument("--progress-file")
    ap.add_argument("--code-revision", default="unknown")
    ap.add_argument("--cli-version", default="unknown")
    ap.add_argument(
        "--provider", default="claude", choices=sorted(design.PROVIDER_MODELS)
    )
    ap.add_argument("--cli-executable", default="claude")
    ap.add_argument("--call-timeout", type=float, default=120.0)
    ap.add_argument("--retry-delays", default="2,5")
    return ap


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    logging.basicConfig(level=logging.WARNING)
    problems = design.pin_problems(args.arm)
    if problems:
        print("settings are not pinned: " + "; ".join(problems), file=sys.stderr)
        return EXIT_UNPINNED
    if args.identity:
        print(json.dumps({"settings_fingerprint": design.settings_fingerprint()}))
        return 0
    blocked: set[str] = set()
    block_network(blocked)
    record = asyncio.run(run_once(args))
    record["blocked_connections"] = sorted(blocked)
    design.atomic_write_json(Path(args.out), record)
    if record["status"] == "aborted":
        return EXIT_STOPPED
    return 1 if record["status"] == "failed" else 0


if __name__ == "__main__":
    sys.exit(main())
