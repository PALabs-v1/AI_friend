"""Slice 4 without a model: `prereg/slice-04-no-model.md` (D-102, D-103).

Replays the dev seeds through the real pipeline with the model appraisal off,
once with `AFFECT_USER_INPUT_ENABLED` off and once with it on, in order and
with the texts shuffled. No model calls and no network.

Run from backend/, with an empty env file so only code defaults apply:

    : > /somewhere/empty.env
    AI_FRIEND_ENV_PATH=/somewhere/empty.env \\
        python -m evals.brainbench.baseline.slice4_nomodel --out /somewhere/run

Exit status: 0 pass, 1 fail, 2 refused or gate failure (no verdict).
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import csv
import logging
import random
import sys
import tempfile
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

import numpy as np

from app import clock
from app.cognitive.event_valence import event_valence
from app.config import Config
from evals.appraisal_feeling import MESSAGES, _git
from evals.brainbench.adapters import build_cognitive_service
from evals.brainbench.baseline import slice4_env as design
from evals.brainbench.baseline.slice4_run import block_network, offline_patches
from evals.brainbench.stats import cliffs_delta
from evals.lifesim.generate import build
from evals.lifesim.personas import PANEL

SEEDS = tuple(range(1005, 1100))
TURNS = 60
LABEL_CUT = 0.1
MINIMUM_DELTA = 0.147
DRAWS = 10_000
BOOTSTRAP_SEED = 20261203
GATE_TOLERANCE = 1e-9
FLAG = "AFFECT_USER_INPUT_ENABLED"
# arm -> (flag on, texts shuffled)
ARMS = {"off": (False, False), "on": (True, False), "on_shuffled": (True, True)}
NAMED_PREFIXES = (
    "I’m heartbroken; ",
    "I’m sad about this; ",
    "I’m thrilled; ",
    "I’m glad; ",
)


class GateFailed(Exception):
    """The replay is not what the preregistration describes: no verdict."""


def conversation(seed: int, turns: int = TURNS) -> list[tuple[str, str, float, Any]]:
    """(turn id, text, label, time) for one dev seed, in lifesim order."""
    archetype = PANEL[(seed - 1000) % len(PANEL)]
    _sim, said, notes, *_ = build(seed, archetype, f"{TURNS}t")
    return [
        (t.turn_id, t.text, float(a.user_valence), t.t)
        for t, a in zip(said[:turns], notes[:turns], strict=True)
    ]


async def replay(
    slots: Sequence[tuple[str, str, float, Any]], flag_on: bool, order: Sequence[int]
) -> list[dict[str, Any]]:
    """One conversation through a fresh real service. `order[i]` names the text
    said in slot i; ids, times and labels stay with the slot."""
    rows: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(
        prefix="slice4-nomodel-", ignore_cleanup_errors=True
    ) as tmp:
        with contextlib.ExitStack() as stack:
            for item in (
                *offline_patches(),
                patch.object(Config, FLAG, flag_on),
                patch.object(Config, "SYSTEM2_APPRAISAL_ENABLED", False),
            ):
                stack.enter_context(item)
            service = build_cognitive_service("architecture_only", Path(tmp))
            cognitive = service.cognitive
            try:
                state = cognitive.state.current_state
                manual = clock.ManualClock(slots[0][3])
                with clock.use_clock(manual):
                    for slot, (turn_id, _, label, when) in enumerate(slots):
                        text = slots[order[slot]][1]
                        manual.set(when)
                        before = (state.mood, state.trust_benevolence)
                        competence = state.trust_competence
                        outputs = [
                            o
                            async for o in cognitive.process_event(
                                {
                                    "id": turn_id,
                                    "type": "USER_MESSAGE",
                                    "content": text,
                                    "metadata": {},
                                }
                            )
                        ]
                        errors = [o for o in outputs if o.get("type") == "error"]
                        vectors = [
                            o["data"] for o in outputs if o.get("type") == "appraisal"
                        ]
                        if errors or len(vectors) != 1:
                            raise GateFailed(f"turn {turn_id} failed: {errors!r}")
                        if cognitive.pipeline._system2_task is not None:
                            raise GateFailed("a model appraisal was started")
                        late = cognitive.last_reflection_task
                        if late is not None and not late.done():
                            await asyncio.wait_for(late, timeout=30)
                        state = cognitive.state.current_state
                        rows.append(
                            {
                                "turn_id": turn_id,
                                "text": text,
                                "label": label,
                                "mood_before": before[0],
                                "mood_delta": state.mood - before[0],
                                "congruence": vectors[0].goal_congruence,
                                "relationship_impact": vectors[0].relationship_impact,
                                "benevolence_delta": state.trust_benevolence
                                - before[1],
                                "competence_delta": state.trust_competence - competence,
                            }
                        )
            finally:
                await service.aclose(timeout=30.0)
    return rows


def check_gate(arm: str, rows: Sequence[dict[str, Any]]) -> int:
    """Flag off, mood never moves. Flag on, it moves by the stated formula.

    Returns how many flag-on turns had relationship impact halved (low trust).
    """
    halved = 0
    for row in rows:
        if arm == "off":
            if row["mood_delta"] != 0.0 or row["mood_before"] != 0.0:
                raise GateFailed(f"flag off moved mood on {row['turn_id']}")
            continue
        v = event_valence(row["text"])
        full, low = 0.5 * v, 0.25 * v
        impact = row["relationship_impact"]
        if abs(row["congruence"] - v) > GATE_TOLERANCE or not (
            abs(impact - full) <= GATE_TOLERANCE or abs(impact - low) <= GATE_TOLERANCE
        ):
            raise GateFailed(f"the appraisal is not the word list on {row['turn_id']}")
        halved += abs(impact - full) > GATE_TOLERANCE
        expected = 0.7 * row["mood_before"] + 0.3 * (0.6 * v + 0.4 * impact)
        if abs(row["mood_before"] + row["mood_delta"] - expected) > GATE_TOLERANCE:
            raise GateFailed(f"mood does not follow the formula on {row['turn_id']}")
    return halved


def _groups(rows: Sequence[dict[str, Any]], key: str) -> tuple[list, list]:
    return (
        [r[key] for r in rows if r["label"] > LABEL_CUT],
        [r[key] for r in rows if r["label"] < -LABEL_CUT],
    )


def separation(rows: Sequence[dict[str, Any]]) -> float:
    """Cliff's delta of mood change, positive against negative turns."""
    positive, negative = _groups(rows, "mood_delta")
    if not positive or not negative:
        raise GateFailed("a comparison needs positive and negative turns")
    return cliffs_delta(negative, positive)


def bad_news_margin(rows: Sequence[dict[str, Any]]) -> float:
    """Share of negative turns scored below 0, minus the share scored above."""
    negative = _groups(rows, "congruence")[1]
    if not negative:
        raise GateFailed("no negative turns")
    return (sum(v < 0 for v in negative) - sum(v > 0 for v in negative)) / len(negative)


def measure(
    arms: dict[str, dict[int, list[dict[str, Any]]]], draws: int = DRAWS
) -> dict[str, Any]:
    """The three pass rules, with intervals from resampling whole seeds."""
    seeds = sorted(arms["on"])
    rng = random.Random(BOOTSTRAP_SEED)
    samples: dict[str, list[float]] = {"direction": [], "words": [], "bad_news": []}

    def values(chosen: Sequence[int]) -> dict[str, float]:
        on = [r for s in chosen for r in arms["on"][s]]
        shuffled = [r for s in chosen for r in arms["on_shuffled"][s]]
        direction = separation(on)
        return {
            "direction": direction,
            "words": direction - separation(shuffled),
            "bad_news": bad_news_margin(on),
        }

    point = values(seeds)
    for _ in range(draws):
        for name, value in values(rng.choices(seeds, k=len(seeds))).items():
            samples[name].append(value)

    rules: dict[str, Any] = {}
    for name, value in point.items():
        low, high = (float(x) for x in np.percentile(samples[name], [2.5, 97.5]))
        passes = low > 0 and (name != "direction" or value >= MINIMUM_DELTA)
        rules[name] = {"value": value, "low": low, "high": high, "passes": passes}
    return {
        "verdict": "pass" if all(r["passes"] for r in rules.values()) else "fail",
        "rules": rules,
    }


def coverage(rows: Sequence[dict[str, Any]]) -> dict[str, dict[str, int]]:
    """How many turns of each label the word list scores, and which way."""
    out = {}
    for name, keep in (
        ("positive", lambda v: v > LABEL_CUT),
        ("negative", lambda v: v < -LABEL_CUT),
        ("neutral", lambda v: abs(v) <= LABEL_CUT),
    ):
        scores = [r["congruence"] for r in rows if keep(r["label"])]
        out[name] = {
            "turns": len(scores),
            "below": sum(v < 0 for v in scores),
            "zero": sum(v == 0 for v in scores),
            "above": sum(v > 0 for v in scores),
        }
    return out


def plain_messages() -> dict[str, Any]:
    """The word list on the 40 messages of the appraisal check. Reported only."""
    out = {}
    for group, messages in MESSAGES.items():
        scores = {m: event_valence(m) for m in messages}
        out[group] = {
            "below": sum(v < 0 for v in scores.values()),
            "zero": sum(v == 0 for v in scores.values()),
            "above": sum(v > 0 for v in scores.values()),
            "scores": scores,
        }
    return out


def trust_changes(rows: Sequence[dict[str, Any]]) -> dict[str, dict[str, float]]:
    out = {}
    for key in ("benevolence_delta", "competence_delta"):
        positive, negative = _groups(rows, key)
        out[key] = {
            "mean_on_positive": float(np.mean(positive)),
            "mean_on_negative": float(np.mean(negative)),
            "total": float(sum(r[key] for r in rows)),
        }
    return out


async def collect(
    seeds: Sequence[int], report=lambda line: None
) -> dict[str, dict[int, list[dict[str, Any]]]]:
    """Every arm of every seed. The flag-off arm runs first: it is the gate."""
    arms: dict[str, dict[int, list[dict[str, Any]]]] = {}
    for arm, (flag_on, shuffled) in ARMS.items():
        arms[arm] = {}
        for done, seed in enumerate(seeds, start=1):
            slots = conversation(seed)
            order = (
                design.shuffled_indices(seed, len(slots))
                if shuffled
                else range(len(slots))
            )
            arms[arm][seed] = await replay(slots, flag_on, order)
            if done % 10 == 0 or done == len(seeds):
                report(f"arm {arm}: {done}/{len(seeds)} seeds")
        check_gate(arm, [r for rows in arms[arm].values() for r in rows])
        report(f"arm {arm}: gate passed")
    return arms


def without_named_feelings(arms) -> dict[str, dict[int, list[dict[str, Any]]]]:
    """Drop, from both arms, the turns whose own message names the feeling."""
    named = {
        seed: {r["turn_id"] for r in rows if r["text"].startswith(NAMED_PREFIXES)}
        for seed, rows in arms["on"].items()
    }
    return {
        arm: {
            seed: [r for r in rows if r["turn_id"] not in named[seed]]
            for seed, rows in arms[arm].items()
        }
        for arm in ("on", "on_shuffled")
    }


def summarize(arms, draws: int = DRAWS) -> dict[str, Any]:
    on = [r for rows in arms["on"].values() for r in rows]
    off = [r for rows in arms["off"].values() for r in rows]
    return {
        **measure(arms, draws),
        "flag_off_separation": separation(off),
        "turns_with_halved_impact": check_gate("on", on),
        "coverage": coverage(on),
        "plain_messages": plain_messages(),
        "trust": {"off": trust_changes(off), "on": trust_changes(on)},
        "without_named_feelings": measure(without_named_feelings(arms), draws),
        "named_feeling_turns": sum(
            abs(r["label"]) > LABEL_CUT and r["text"].startswith(NAMED_PREFIXES)
            for r in off
        ),
    }


def write_turns(path: Path, arms) -> None:
    fields = ["arm", "seed", *next(iter(arms["on"].values()))[0]]
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for arm, seeds in arms.items():
            for seed, rows in seeds.items():
                writer.writerows({"arm": arm, "seed": seed, **r} for r in rows)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, required=True, help="a new folder")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.CRITICAL)

    problems = design.pin_problems("current")
    if problems:
        print("refused: " + "; ".join(problems), file=sys.stderr)
        return 2
    if args.out.exists():
        print(f"refused: {args.out} already exists", file=sys.stderr)
        return 2
    args.out.mkdir(parents=True)

    def report(line: str) -> None:
        print(f"[slice 4 no-model] {datetime.now(UTC):%H:%M:%S} {line}", flush=True)

    blocked: set[str] = set()
    block_network(blocked)
    record: dict[str, Any] = {
        "commit": _git("rev-parse", "HEAD"),
        "uncommitted_changes": bool(_git("status", "--porcelain", "-uno")),
        "settings_fingerprint": design.settings_fingerprint(),
        "seeds": [SEEDS[0], SEEDS[-1]],
        "turns_per_seed": TURNS,
        "started": datetime.now(UTC).isoformat(),
    }
    try:
        arms = asyncio.run(collect(SEEDS, report))
        write_turns(args.out / "turns.csv", arms)
        report("scoring")
        record |= summarize(arms)
    except GateFailed as exc:
        record |= {"verdict": "no_verdict", "reason": str(exc)}
    record["finished"] = datetime.now(UTC).isoformat()
    record["blocked_connections"] = sorted(blocked)
    design.atomic_write_json(args.out / "summary.json", record)
    report(f"verdict: {record['verdict']}")
    for name, rule in record.get("rules", {}).items():
        report(
            f"{name}: {rule['value']:+.3f} (95% {rule['low']:+.3f} to "
            f"{rule['high']:+.3f}) {'passes' if rule['passes'] else 'fails'}"
        )
    return {"pass": 0, "fail": 1}.get(record["verdict"], 2)


if __name__ == "__main__":
    sys.exit(main())
