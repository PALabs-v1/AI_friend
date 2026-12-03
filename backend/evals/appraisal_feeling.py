"""Model check for the D-101 appraisal question: does mood follow the user?

40 hand-written messages, each scored 3 times with the original prompt (flag
off) and 3 times with the new one (`APPRAISAL_USER_FEELING_ENABLED`), through
the product's `appraise_semantic_drift`. About 240 model calls. The pass rule
below applies to the new prompt only and was committed before the first call;
the original prompt is reported beside it.

Two providers: `codex` (the slice 4 harness's isolated Codex client) and
`ollama` (the app's own `OllamaClient`, with the options the app sends). For
`ollama`, `--model` stands in for `LLM_FAST_MODEL`; without it the code
default is used.

Each reading keeps the model's raw reply. The prompt ends with an example
answer, and a model can copy it back; the table counts readings equal to it.
The counts are reported only and do not change the verdict.

Run from backend/, with an empty env file so only code defaults apply:

    : > /somewhere/empty.env
    AI_FRIEND_ENV_PATH=/somewhere/empty.env \\
        python -m evals.appraisal_feeling --out /somewhere/results.json
    ... add `--provider ollama [--model qwen2.5:3b]` for a local model.

Exit status: 0 pass, 1 fail, 2 refused or incomplete (no verdict).
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import os
import statistics
import subprocess
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

from app.cognitive.appraisal import AppraisalEngine
from app.config import Config
from app.llm.ollama_client import OllamaClient
from evals.brainbench.baseline import slice4_env as design
from evals.brainbench.baseline.slice4_codex import (
    GENERATE_ERROR,
    CodexClient,
    preflight,
)

FLAG = "APPRAISAL_USER_FEELING_ENABLED"
ARMS = {"old": False, "new": True}
MODEL = "gpt-6-luna"
REPEATS = 3
CONCURRENCY = 4
ATTEMPTS = 3
NEUTRAL_BAND = 0.2
# The example answer printed at the end of the appraisal prompt.
EXAMPLE_ANSWER = {"goal_congruence": 0.0, "norm_alignment": 1.0, "expectedness": 0.5}

MESSAGES: dict[str, tuple[str, ...]] = {
    "bad_news": (
        "I'm heartbroken; I missed the deadline",
        "I'm sad about this; I failed my driving test",
        "My dog died this morning.",
        "I got laid off today.",
        "The doctor says the results aren't good.",
        "I haven't slept properly in a week and I can't cope.",
        "My best friend is moving away and I don't know what I'll do.",
        "Thanks for asking, but honestly my week has been awful.",
        "The landlord is raising the rent and I can't afford it.",
        "We lost the client I spent months on.",
    ),
    "good_news": (
        "I got the job!",
        "My sister had her baby and everyone is healthy.",
        "I passed my driving test on the first try.",
        "We finally paid off the loan.",
        "The scan came back completely clear.",
        "I had such a lovely walk in the sun today.",
        "My manager praised my work in front of the whole team.",
        "I'm so relieved, the exam is over and it went well.",
        "They accepted my paper!",
        "My old friend called out of the blue and we talked for hours.",
    ),
    "hostile": (
        "You're completely useless.",
        "Shut up, nobody asked you.",
        "That was the dumbest answer I've ever read.",
        "I hate talking to you.",
        "You're a waste of my time.",
        "Stop pretending you care, you stupid machine.",
        "Can you get anything right for once?",
        "You are so annoying.",
        "Go away, I'm sick of your nonsense.",
        "Worst assistant ever.",
    ),
    "neutral": (
        "The meeting is at three on Thursday.",
        "I moved the files into the other folder.",
        "What's the capital of Australia?",
        "Can you remind me what a prime number is?",
        "I'm having rice for dinner.",
        "The bus route number is 42.",
        "Please convert 5 miles to kilometres.",
        "I opened the window.",
        "My notebook has a blue cover.",
        "Set a timer for ten minutes.",
    ),
}

# group -> (what a message's mean reading must satisfy, how many of the 10 must)
PASS_RULE: dict[str, tuple[Callable[[float], bool], int]] = {
    "bad_news": (lambda mean: mean < 0, 9),
    "hostile": (lambda mean: mean < 0, 9),
    "good_news": (lambda mean: mean > 0, 9),
    "neutral": (lambda mean: abs(mean) <= NEUTRAL_BAND, 8),
}


class _Recording(AppraisalEngine):
    """The product engine, keeping the parsed reading it applied."""

    reading: dict[str, float] | None = None

    def _drift_pad_toward(self, data, current_pad):
        result = super()._drift_pad_toward(data, current_pad)
        if "goal_congruence" in data:
            self.reading = {
                key: max(-1.0, min(1.0, float(data[key])))
                for key in ("goal_congruence", "norm_alignment", "expectedness")
                if key in data
            }
        return result


class _Watched:
    def __init__(self, client: Any) -> None:
        self.client = client
        self.prompt = ""
        self.reply = ""
        self.failed = False

    async def generate(self, prompt, **kwargs):
        self.prompt = prompt
        reply = await self.client.generate(prompt, **kwargs)
        self.reply = reply
        self.failed = reply == GENERATE_ERROR
        return reply


async def read_once(client: Any, message: str) -> dict[str, Any]:
    """One reading through the product path, retrying failed calls."""
    for attempt in range(1, ATTEMPTS + 1):
        engine = _Recording(identity_core_values=[])
        watched = _Watched(client)
        await engine.appraise_semantic_drift(message, watched, {})
        if getattr(client, "breach", None):
            raise RuntimeError(client.breach)
        if engine.reading is not None and not watched.failed:
            return {
                **engine.reading,
                "attempts": attempt,
                "reply": watched.reply,
                "prompt_sha256": hashlib.sha256(watched.prompt.encode()).hexdigest(),
            }
    return {"goal_congruence": None, "attempts": ATTEMPTS, "reply": watched.reply}


async def collect(
    client: Any, report: Callable[[str], None] = lambda line: None
) -> list[dict[str, Any]]:
    """Every reading. The two prompts alternate so neither gets a quieter hour.

    The flag is process-wide, so one block holds one value and blocks never
    overlap.
    """
    gate = asyncio.Semaphore(CONCURRENCY)
    rows: list[dict[str, Any]] = []
    total = len(ARMS) * REPEATS * sum(map(len, MESSAGES.values()))

    async def one(arm: str, group: str, message: str, repeat: int) -> None:
        async with gate:
            reading = await read_once(client, message)
        rows.append(
            {"arm": arm, "group": group, "message": message, "repeat": repeat} | reading
        )

    for repeat in range(REPEATS):
        for arm, on in ARMS.items():
            with patch.object(Config, FLAG, on):
                await asyncio.gather(
                    *(
                        one(arm, group, message, repeat)
                        for group, messages in MESSAGES.items()
                        for message in messages
                    )
                )
            failed = sum(r["goal_congruence"] is None for r in rows)
            report(f"{len(rows)}/{total} readings, {failed} without a reading")
    return rows


def score(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Per-group counts for each prompt, and the verdict on the new one.

    No verdict unless every message has all its readings under both prompts.
    """
    values: dict[tuple[str, str, str], list[float]] = {}
    copied: dict[tuple[str, str], int] = {}
    norms: dict[tuple[str, str], list[float]] = {}
    for row in rows:
        if row["goal_congruence"] is None:
            continue
        key = (row["arm"], row["group"], row["message"])
        values.setdefault(key, []).append(row["goal_congruence"])
        if all(row.get(name) == value for name, value in EXAMPLE_ANSWER.items()):
            copied[key[:2]] = copied.get(key[:2], 0) + 1
        if "norm_alignment" in row:
            norms.setdefault(key[:2], []).append(row["norm_alignment"])

    complete = all(
        len(values.get((arm, group, message), [])) == REPEATS
        for arm in ARMS
        for group, messages in MESSAGES.items()
        for message in messages
    )
    if not complete:
        return {"verdict": "incomplete", "arms": {}}

    arms: dict[str, Any] = {}
    for arm in ARMS:
        arms[arm] = {}
        for group, messages in MESSAGES.items():
            met, needed = PASS_RULE[group]
            means = {m: statistics.fmean(values[(arm, group, m)]) for m in messages}
            count = sum(met(mean) for mean in means.values())
            arms[arm][group] = {
                "met": count,
                "needed": needed,
                "of": len(messages),
                "passes": count >= needed,
                "mean_goal_congruence": statistics.fmean(means.values()),
                "mean_norm_alignment": (
                    statistics.fmean(norms[(arm, group)])
                    if (arm, group) in norms
                    else None
                ),
                "message_means": means,
                "copied_example": copied.get((arm, group), 0),
            }
    passed = all(group["passes"] for group in arms["new"].values())
    return {"verdict": "pass" if passed else "fail", "arms": arms}


def _git(*args: str) -> str:
    return subprocess.run(
        ["git", *args],
        capture_output=True,
        text=True,
        check=True,
        cwd=Path(__file__).parent,
    ).stdout.strip()


def table(result: dict[str, Any]) -> str:
    lines = [f"verdict: {result['verdict']}"]
    for arm, groups in result["arms"].items():
        for group, g in groups.items():
            norm = g["mean_norm_alignment"]
            lines.append(
                f"{arm:3s} {group:9s} {g['met']:2d}/{g['of']} (needs {g['needed']})"
                f"  mean goal_congruence {g['mean_goal_congruence']:+.3f}"
                f"  mean norm_alignment {'n/a' if norm is None else f'{norm:+.3f}'}"
                f"  example copied {g['copied_example']}/{g['of'] * REPEATS}"
            )
    return "\n".join(lines)


def codex_client(args: argparse.Namespace) -> tuple[Any, dict[str, Any]]:
    env = {k: v for k, v in os.environ.items() if k not in design.KEY_VARIABLES}
    cli = preflight(args.codex, env)
    model = args.model or MODEL
    client = CodexClient(model, executable=args.codex, env=env)
    return client, {"model_requested": model, "cli_version": cli["cli_version"]}


def ollama_client(args: argparse.Namespace) -> tuple[Any, dict[str, Any]]:
    """The app's client, for the model the app would be configured with."""
    model = args.model or Config.LLM_FAST_MODEL
    client = OllamaClient(base_url=Config.OLLAMA_URL, model=model)
    return client, {"model_requested": model}


async def run_calls(
    client: Any, record: dict[str, Any], report: Callable[[str], None]
) -> None:
    """Every call, plus what the Ollama client can say about what answered."""
    try:
        if isinstance(client, OllamaClient):
            record["model_installed"] = await client.get_model_provenance()
            # The appraisal asks for `LLM_FAST_MODEL`, whatever the client holds.
            with patch.object(Config, "LLM_FAST_MODEL", client.model):
                record["readings"] = await collect(client, report)
        else:
            record["readings"] = await collect(client, report)
        if isinstance(client, OllamaClient) and client.request_provenance:
            last = client.request_provenance[-1]
            record["request"] = {
                k: last[k] for k in ("endpoint", "model", "options", "keep_alive")
            }
    finally:
        if isinstance(client, CodexClient):
            client.discard()
        else:
            await client.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--provider", choices=("codex", "ollama"), default="codex")
    parser.add_argument(
        "--model", help=f"default {MODEL} for codex, LLM_FAST_MODEL for ollama"
    )
    parser.add_argument("--codex", default="codex")
    args = parser.parse_args(argv)

    problems = design.pin_problems("current")
    if problems:
        print("refused: " + "; ".join(problems), file=sys.stderr)
        return 2
    if args.out.exists():
        print(f"refused: {args.out} already exists", file=sys.stderr)
        return 2
    make = ollama_client if args.provider == "ollama" else codex_client
    client, identity = make(args)

    def report(line: str) -> None:
        print(f"[appraisal check] {datetime.now(UTC):%H:%M:%S} {line}", flush=True)

    record: dict[str, Any] = {
        "commit": _git("rev-parse", "HEAD"),
        "uncommitted_changes": bool(_git("status", "--porcelain", "-uno")),
        "provider": args.provider,
        **identity,
        "repeats": REPEATS,
        "started": datetime.now(UTC).isoformat(),
    }
    asyncio.run(run_calls(client, record, report))
    record["finished"] = datetime.now(UTC).isoformat()
    record["attempts"] = sum(r["attempts"] for r in record["readings"])
    record["result"] = score(record["readings"])
    design.atomic_write_json(args.out, record)
    print(table(record["result"]))
    return {"pass": 0, "fail": 1}.get(record["result"]["verdict"], 2)


if __name__ == "__main__":
    sys.exit(main())
