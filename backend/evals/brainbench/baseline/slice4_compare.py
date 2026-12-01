"""May another model stand in for Opus? The rule in
`docs/brain-v4/prereg/slice-04-codex-match.md` (D-086), fixed before any
result from the other model. Makes no model call.

From backend/:
  python -m evals.brainbench.baseline.slice4_compare \
      --opus1 DIR --opus2 DIR --candidate DIR --candidate-model gpt-6-luna
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from evals.brainbench.baseline import slice4_env as design
from evals.brainbench.baseline.slice4_summary import load_record, run_path

ARM = "current"
SEEDS = (1000, 1001)
TURNS = 37
NO_CHANGE = 0.01  # a mood change this small counts as no change
GAP_FACTOR = 1.5
AGREEMENT_MARGIN = 0.05


class NotComparable(Exception):
    """The inputs are not the three runs the rule describes."""


def mood_changes(raw: Path, model: str) -> dict[str, float]:
    """Mood change by turn, from the two runs under one data folder."""
    changes: dict[str, float] = {}
    for seed in SEEDS:
        path = run_path(raw, ARM, seed, 0)
        record, state = load_record(path)
        if record is None or state != "ok":
            raise NotComparable(f"{path} is {state}; all runs must be ok")
        if record["model_requested"] != model:
            raise NotComparable(
                f"{path} ran {record['model_requested']}, expected {model}"
            )
        if len(record["outcomes"]) != TURNS:
            raise NotComparable(f"{path} has {len(record['outcomes'])} turns")
        for outcome in record["outcomes"]:
            changes[f"{seed}/{outcome['turn_id']}"] = outcome["valence_delta"]
    if len(changes) != TURNS * len(SEEDS):
        raise NotComparable(f"{raw} has repeated turn ids")
    return changes


def direction(change: float) -> int:
    if change > NO_CHANGE:
        return 1
    return -1 if change < -NO_CHANGE else 0


def gap_and_agreement(a: dict[str, float], b: dict[str, float]) -> tuple[float, float]:
    if a.keys() != b.keys():
        raise NotComparable("the runs did not replay the same turns")
    gap = sum(abs(a[k] - b[k]) for k in a) / len(a)
    agreement = sum(direction(a[k]) == direction(b[k]) for k in a) / len(a)
    return gap, agreement


def judge(
    opus1: dict[str, float], opus2: dict[str, float], candidate: dict[str, float]
) -> dict[str, Any]:
    own_gap, own_agreement = gap_and_agreement(opus1, opus2)
    pairs = [gap_and_agreement(candidate, other) for other in (opus1, opus2)]
    gap = sum(p[0] for p in pairs) / 2
    agreement = sum(p[1] for p in pairs) / 2
    gap_limit = GAP_FACTOR * own_gap
    agreement_floor = own_agreement - AGREEMENT_MARGIN
    # The tolerance absorbs rounding only, so that a value exactly on a limit
    # passes, as "at most" and "at least" require.
    gap_ok = gap <= gap_limit + 1e-12
    agreement_ok = agreement >= agreement_floor - 1e-12
    return {
        "turns": len(opus1),
        "opus_against_opus": {"gap": own_gap, "agreement": own_agreement},
        "candidate_against_opus": {"gap": gap, "agreement": agreement},
        "limits": {"gap_at_most": gap_limit, "agreement_at_least": agreement_floor},
        "gap_ok": gap_ok,
        "agreement_ok": agreement_ok,
        "verdict": "pass" if gap_ok and agreement_ok else "fail",
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--opus1", required=True)
    ap.add_argument("--opus2", required=True)
    ap.add_argument("--candidate", required=True)
    ap.add_argument("--candidate-model", required=True)
    args = ap.parse_args(argv)
    try:
        result = judge(
            mood_changes(Path(args.opus1), design.MODEL),
            mood_changes(Path(args.opus2), design.MODEL),
            mood_changes(Path(args.candidate), args.candidate_model),
        )
    except NotComparable as exc:
        print(f"not comparable: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
