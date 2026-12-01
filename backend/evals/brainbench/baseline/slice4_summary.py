"""Score a slice 4 data set. Only complete repeats are pooled, and everything
left out is listed with its reason. Makes no model call.
"""

from __future__ import annotations

import itertools
import json
from pathlib import Path
from typing import Any

from evals.brainbench.affect_suite import user_valence_reaches_mood
from evals.brainbench.baseline import slice4_env as design
from evals.brainbench.stats import SuiteOutcome

VOID_BAND = 0.165  # D-050: above this, noise alone voids the rule
PASS_GAP = 0.33  # D-050: winner delta minus its shuffled control
PAIRS = {
    "baseline": ("current", "shuffled"),
    "winner": ("winner", "winner_shuffled"),
}


def run_path(raw: Path, arm: str, seed: int, repeat: int) -> Path:
    return raw / arm / f"seed{seed}_rep{repeat}.json"


def load_record(path: Path) -> tuple[dict[str, Any] | None, str]:
    """(record, state). The state is `missing`, `unreadable` or its status."""
    if not path.exists():
        return None, "missing"
    try:
        record = json.loads(path.read_text())
        return record, str(record["status"])
    except (OSError, ValueError, KeyError, TypeError):
        return None, "unreadable"


# Manifest identity field -> the run file field that must equal it.
_IDENTITY_FIELDS = {
    "code_tree": "code_revision",
    "settings_fingerprint": "settings_fingerprint",
    "model": "model_requested",
    "cli_version": "cli_version",
    "embedder": "embedder",
}


def mismatched_fields(record: dict[str, Any], identity: dict[str, str]) -> list[str]:
    """Where a scored run file disagrees with the manifest it sits under."""
    return sorted(
        name
        for name, key in _IDENTITY_FIELDS.items()
        if record.get(key) != identity.get(name)
    )


def _outcomes(record: dict[str, Any], skip: set[int]) -> list[SuiteOutcome]:
    return [
        SuiteOutcome(
            probe_key=o["turn_id"],
            persona_seed=record["seed"],
            suite="affect",
            categories=("affect",),
            metrics={
                "valence_delta": o["valence_delta"],
                "oracle_user_valence": o["oracle_user_valence"],
            },
            mode="llm_augmented",
        )
        for turn, o in enumerate(record["outcomes"], start=1)
        if turn not in skip
    ]


def _delta(outcomes: list[SuiteOutcome]) -> dict[str, Any] | None:
    try:
        return user_valence_reaches_mood(outcomes)
    except ValueError:  # no positive or no negative turn
        return None


def _unrecovered_turns(record: dict[str, Any]) -> set[int]:
    """Turns where some call failed on every attempt."""
    last: dict[int, dict[str, Any]] = {}
    for call in record["calls"]:
        last[call["call_id"]] = call
    return {c["turn_index"] for c in last.values() if c["failed"]}


def _spend(records: list[dict[str, Any]]) -> dict[str, int]:
    """Attempts made by these run files. A run killed before it could write its
    calls leaves only the count from its last progress report, so that number
    can be a few short and says nothing about retries or failures.
    """
    calls = [c for r in records for c in r.get("calls", [])]
    return {
        "runs": len(records),
        "attempts": len(calls) + sum(r.get("attempts_before_stop", 0) for r in records),
        "retries": sum(c["attempt"] > 1 for c in calls),
        "failed_attempts": sum(c["failed"] for c in calls),
        "attempts_with_cli_notices": sum("cli_notices" in c for c in calls),
    }


def noise_band(values: list[float]) -> float | None:
    """D-048: the largest pairwise gap."""
    if len(values) < 2:
        return None
    return max(abs(a - b) for a, b in itertools.combinations(values, 2))


def _round(value: float | None) -> float | None:
    return None if value is None else round(value, 4)


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def summarize_arm(
    raw: Path, arm: str, shape: dict[str, Any], identity: dict[str, str]
) -> dict[str, Any]:
    expected_turns = shape["max_turns"] or shape["turns"]
    records: dict[tuple[int, int], dict[str, Any]] = {}
    states: dict[tuple[int, int], str] = {}
    for seed in shape["seeds"]:
        for repeat in range(shape["repeats"]):
            record, state = load_record(run_path(raw, arm, seed, repeat))
            if state in ("ok", "invalid") and mismatched_fields(record, identity):
                state, record = "not_from_this_data_set", None
            elif state == "ok" and record["n_turns_replayed"] != expected_turns:
                state = "short"
            states[seed, repeat] = state
            if record is not None:
                records[seed, repeat] = record

    pooled: list[float] = []
    pooled_clean: list[float] = []
    by_repeat: list[dict[str, Any]] = []
    left_out: list[dict[str, Any]] = []
    for repeat in range(shape["repeats"]):
        gaps = {
            str(seed): states[seed, repeat]
            for seed in shape["seeds"]
            if states[seed, repeat] != "ok"
        }
        if gaps:
            left_out.append({"repeat": repeat, "seeds_not_ok": gaps})
            continue
        runs = [records[seed, repeat] for seed in shape["seeds"]]
        result = _delta([o for r in runs for o in _outcomes(r, set())])
        if result is None:
            left_out.append({"repeat": repeat, "reason": "one valence class is empty"})
            continue
        pooled.append(result["cliffs_delta"])
        by_repeat.append(
            {"repeat": repeat, **{k: _round(v) for k, v in result.items()}}
        )
        clean = _delta([o for r in runs for o in _outcomes(r, _unrecovered_turns(r))])
        if clean is not None:
            pooled_clean.append(clean["cliffs_delta"])

    per_seed = {}
    for seed in shape["seeds"]:
        deltas = [
            result["cliffs_delta"]
            for repeat in range(shape["repeats"])
            if states[seed, repeat] == "ok"
            and (result := _delta(_outcomes(records[seed, repeat], set())))
        ]
        per_seed[str(seed)] = {
            "deltas": [_round(d) for d in deltas],
            "mean": _round(_mean(deltas)),
            "noise_band": _round(noise_band(deltas)),
        }

    calls = [c for r in records.values() for c in r["calls"]]
    final: dict[tuple, dict[str, Any]] = {}
    for key, record in records.items():
        for call in record["calls"]:
            final[(*key, call["call_id"])] = call
    archived = sorted((raw / "_archive" / arm).glob("*.json"))
    return {
        "runs_expected": len(states),
        "runs_by_state": {
            s: sum(v == s for v in states.values())
            for s in sorted(set(states.values()))
        },
        "invalid_runs": [
            {"seed": s, "repeat": r, "turns": records[s, r]["invalid_turns"]}
            for (s, r), state in states.items()
            if state == "invalid"
        ],
        "repeated_runs_archived": [p.name for p in archived],
        # Calls spent on this arm, including runs that were later repeated. The
        # counts below it cover only the run files now in place.
        "spent_including_archived": _spend(
            [*records.values(), *(r for p in archived if (r := load_record(p)[0]))]
        ),
        "attempts": len(calls),
        "calls": len(final),
        "retries": sum(c["attempt"] > 1 for c in calls),
        "cancelled_attempts": sum(bool(c.get("cancelled")) for c in calls),
        "failed_attempts": sum(c["failed"] for c in calls),
        "unrecovered_calls": sum(c["failed"] for c in final.values()),
        "complete_repeats": len(pooled),
        "repeats_left_out": left_out,
        "pooled_by_repeat": by_repeat,
        "pooled_delta_mean": _round(_mean(pooled)),
        "pooled_noise_band": _round(noise_band(pooled)),
        "pooled_delta_mean_excluding_unrecovered_turns": _round(_mean(pooled_clean)),
        "per_seed": per_seed,
        "_exact": {"mean": _mean(pooled), "band": noise_band(pooled)},
    }


def _approved_design(shape: dict[str, Any]) -> bool:
    return (
        tuple(shape["seeds"]) == design.DEFAULT_SEEDS
        and shape["repeats"] == design.DESIGN_REPEATS
        and shape["turns"] == design.DESIGN_TURNS
        and shape["max_turns"] is None
    )


def compare(
    name: str, arms: dict[str, Any], manifest: dict[str, Any]
) -> dict[str, Any]:
    main_arm, control = PAIRS[name]
    shape = manifest["design"]
    a, b = arms[main_arm], arms[control]
    out: dict[str, Any] = {"arms": [main_arm, control]}
    identities = [dict(manifest["arms"][x]) for x in (main_arm, control)]
    if identities[0] != identities[1]:
        return out | {"verdict": "refused_arms_ran_on_different_code_or_settings"}
    if identities[0]["code_tree"].endswith("+dirty"):
        return out | {"verdict": "not_a_result_uncommitted_code"}
    if not _approved_design(shape):
        return out | {"verdict": "not_a_result_not_the_approved_design"}
    needed = design.DESIGN_REPEATS
    if a["complete_repeats"] < needed or b["complete_repeats"] < needed:
        return out | {"verdict": "incomplete"}
    gap = a["_exact"]["mean"] - b["_exact"]["mean"]
    larger = max(a["_exact"]["band"], b["_exact"]["band"])
    out |= {
        "delta_minus_control": _round(gap),
        "larger_noise_band": _round(larger),
        "void_threshold": VOID_BAND,
    }
    if larger > VOID_BAND:
        return out | {"verdict": "void_not_measurable_at_this_tier"}
    if name == "baseline":
        return out | {"verdict": "measured"}
    passed = gap >= PASS_GAP and gap > 2 * larger
    return out | {"verdict": "pass" if passed else "fail"}


def summarize(raw: Path) -> dict[str, Any]:
    path = raw / "manifest.json"
    if not path.exists():
        return {"error": f"no manifest.json in {raw}; nothing to summarize"}
    manifest = json.loads(path.read_text())
    shape = manifest["design"]
    arms = {
        arm: summarize_arm(raw, arm, shape, identity)
        for arm, identity in sorted(manifest["arms"].items())
    }
    comparisons = {
        name: compare(name, arms, manifest)
        for name, pair in PAIRS.items()
        if all(a in arms for a in pair)
    }
    # The winner's rule is also void when the baseline's own noise voids it.
    if comparisons.get("baseline", {}).get("verdict", "").startswith(
        "void"
    ) and comparisons.get("winner", {}).get("verdict") in {"pass", "fail"}:
        comparisons["winner"]["verdict"] = "void_not_measurable_at_this_tier"
    for arm in arms.values():
        del arm["_exact"]
    return {"manifest": manifest, "arms": arms, "comparisons": comparisons}
