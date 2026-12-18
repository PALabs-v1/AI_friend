"""Slice 7 gold: lifesim slot claims, their counts, and the no-model oracle replay.

`prereg/slice-07.md` scores the belief writer against `Annotation.claims` from
the lifesim generator, restricted to *slot claims* (the user's own persistent
attributes and the city, employer, job title, birthday, partner and name of the
people they mention). Plans, pets, goals and projects are not slot claims.

This module is deterministic and makes no model call. It provides:

* `load_run` / `gold_claims`: one generated run as turns plus gold slot claims.
* `count_run` / `count_panel`: the counts the plan quotes (revision 4 asked for
  a committed counter before any floor is frozen).
* `OracleExtractor` and `replay_gold`: the gold-replay control, which feeds the
  oracle claims through the real `BeliefWriter` and store with no model, and
  checks the history-preserved property (rule 6) and the end-of-stream current
  value (rule 7).

Run from `backend/`:  python -m evals.belief_gold counts --split validation --horizon 1y --count 12
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.cognitive.belief_writer import BeliefWriter, load_predicates
from app.state.temporal_store import TemporalMemoryStore

from .lifesim.personas import PANEL
from .lifesim.splits import SPLITS

# Person-level attributes the writer's predicates cover.
PERSON_PREDICATE = {
    "city": "lives_in",
    "employer": "works_at",
    "job_title": "job_title_is",
    "birthday": "birthday_is",
    "partner": "partner_is",
    "name": "name_is",
}


def user_predicates() -> dict[str, str]:
    """Lifesim user attribute -> predicate, from the frozen predicate list."""
    return {
        entry["gold"]: name
        for name, entry in load_predicates().items()
        if entry["gold"]
    }


@dataclass(frozen=True)
class GoldClaim:
    turn_id: str
    session_id: str
    t: float
    entity: str
    attribute: str
    predicate: str
    value: str
    subjects: frozenset[str]  # accepted normalized subjects
    subject_text: str  # how the user would say it: "I" or the person's name
    truthful: bool
    hedged: bool
    assertion_id: str | None
    corrects: bool
    ended: bool  # a true claim about a value that had already ended at the turn


@dataclass
class Run:
    path: Path
    seed: int
    archetype: str
    turns: list[dict[str, Any]]
    gold: list[GoldClaim]
    timeline: dict[str, dict[str, Any]]
    people: dict[str, dict[str, Any]]
    user_name: str
    annotations: dict[str, dict[str, Any]] = field(default_factory=dict)


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def _timestamp(text: str) -> float:
    return datetime.fromisoformat(text).replace(tzinfo=UTC).timestamp()


def _person_subjects(person: dict[str, Any]) -> frozenset[str]:
    subjects = {"person:" + str(person["name"]).casefold()}
    relation = person.get("relation")
    if relation:
        subjects.add("user." + str(relation).casefold().replace(" ", "_"))
    return frozenset(subjects)


def load_run(path: Path) -> Run:
    path = Path(path)
    manifest = json.loads((path / "manifest.json").read_text(encoding="utf-8"))
    world = json.loads((path / "oracle" / "world.json").read_text(encoding="utf-8"))
    turns = _read_jsonl(path / "public" / "turns.jsonl")
    annotations = {
        a["turn_id"]: a for a in _read_jsonl(path / "oracle" / "annotations.jsonl")
    }
    timeline = {
        r["assertion_id"]: r for r in _read_jsonl(path / "oracle" / "timeline.jsonl")
    }
    people = world["people"]
    run = Run(
        path=path,
        seed=int(manifest["seed"]),
        archetype=str(manifest["archetype"]),
        turns=turns,
        gold=[],
        timeline=timeline,
        people=people,
        user_name=str(world["user_name"]),
        annotations=annotations,
    )
    run.gold = gold_claims(run)
    return run


def _ended(
    run: Run, claim: dict[str, Any], turn_time: str, annotation: dict[str, Any]
) -> bool:
    """True when the claim is true but names a value that had already ended.

    An explicit correction states its value as the present one, so it is never
    "ended" even when the timeline has since moved on.
    """
    if annotation.get("corrects_turn") is not None:
        return False
    assertion = run.timeline.get(claim.get("assertion_id") or "")
    if not assertion or not claim["truthful"] or not assertion.get("valid_to"):
        return False
    return _timestamp(assertion["valid_to"]) <= _timestamp(turn_time)


def _resolve_value(run: Run, value: str) -> str:
    person = run.people.get(value)
    return str(person["name"]) if person else value


def gold_claims(run: Run) -> list[GoldClaim]:
    """Slot claims in turn order. Plan, pet, goal and project claims are skipped."""
    user_map = user_predicates()
    by_turn = {t["turn_id"]: t for t in run.turns}
    claims: list[GoldClaim] = []
    for turn in run.turns:
        annotation = run.annotations.get(turn["turn_id"])
        if not annotation:
            continue
        for claim in annotation["claims"]:
            entity = claim["entity"]
            if entity == "user":
                predicate = user_map.get(claim["attribute"])
                subjects = frozenset({"user"})
                subject_text = "I"
            elif entity.startswith("person:") and entity in run.people:
                predicate = PERSON_PREDICATE.get(claim["attribute"])
                subjects = _person_subjects(run.people[entity])
                subject_text = str(run.people[entity]["name"])
            else:
                continue
            if predicate is None:
                continue
            claims.append(
                GoldClaim(
                    turn_id=turn["turn_id"],
                    session_id=turn["session_id"],
                    t=_timestamp(by_turn[turn["turn_id"]]["t"]),
                    entity=entity,
                    attribute=claim["attribute"],
                    predicate=predicate,
                    value=_resolve_value(run, str(claim["value"])),
                    subjects=subjects,
                    subject_text=subject_text,
                    truthful=bool(claim["truthful"]),
                    hedged=bool(claim.get("hedged", False)),
                    assertion_id=claim.get("assertion_id"),
                    corrects=annotation.get("corrects_turn") is not None,
                    ended=_ended(run, claim, by_turn[turn["turn_id"]]["t"], annotation),
                )
            )
    return claims


# --- counts ----------------------------------------------------------------

# Slot-like claims the frozen predicate list cannot represent. The plan's quoted
# totals (1,279 records, 444 assertions, 118 pairs) include them; the writer's
# gold does not, so both are reported.
UNMAPPED_SLOT_KINDS = {
    ("person", "status"),
    ("person", "relation"),
    ("belief", "stance"),
}


def unmapped_slot_assertions(run: Run) -> list[tuple[str, str | None]]:
    """(turn_id, assertion_id) of each slot-like claim with no predicate."""
    found = []
    for turn_id, annotation in run.annotations.items():
        for claim in annotation["claims"]:
            kind = (claim["entity"].split(":")[0], claim["attribute"])
            if kind in UNMAPPED_SLOT_KINDS:
                found.append((turn_id, claim.get("assertion_id")))
    return found


def count_run(run: Run) -> dict[str, int]:
    claimed = {c.assertion_id for c in run.gold if c.assertion_id}
    pairs = sum(
        1
        for assertion_id in claimed
        if (previous := run.timeline[assertion_id].get("supersedes")) in claimed
        and previous is not None
    )
    unmapped = unmapped_slot_assertions(run)
    everything = claimed | {a for _, a in unmapped if a}
    pairs_all = sum(
        1
        for assertion_id in everything
        if (previous := run.timeline[assertion_id].get("supersedes")) in everything
        and previous is not None
    )
    names = Counter(
        str(p["name"]).casefold()
        for p in run.people.values()
        if any(p["entity"] == c.entity for c in run.gold)
    )
    return {
        "turns": len(run.turns),
        "claim_turns": len({c.turn_id for c in run.gold}),
        "slot_claim_records": len(run.gold),
        "unique_slot_assertions": len(claimed),
        "supersession_pairs": pairs,
        "correction_turns": len({c.turn_id for c in run.gold if c.corrects}),
        "truthful_false": sum(1 for c in run.gold if not c.truthful),
        "hedged": sum(1 for c in run.gold if c.hedged),
        "user_self_claims": sum(1 for c in run.gold if c.entity == "user"),
        "unmapped_slot_records": len(unmapped),
        "unmapped_slot_assertions": len(everything - claimed),
        "supersession_pairs_incl_unmapped": pairs_all,
        "name_collisions": sum(1 for n in names.values() if n > 1),
    }


def count_panel(runs: list[Run]) -> dict[str, int]:
    total: Counter[str] = Counter()
    for run in runs:
        total.update(count_run(run))
    return dict(total)


# --- the no-model oracle ---------------------------------------------------


class OracleExtractor:
    """Answers each turn with its gold slot claims, as a perfect model would.

    The span is the whole turn, so the writer's span check passes by
    construction. Used only to test the writer and store with no model.
    """

    name = "oracle"

    def __init__(self, run: Run) -> None:
        self.by_text: dict[str, list[GoldClaim]] = {}
        text_of = {t["turn_id"]: t["text"] for t in run.turns}
        for claim in run.gold:
            self.by_text.setdefault(claim.turn_id, []).append(claim)
        self._text_of = text_of
        self._current: str | None = None

    def aim(self, turn_id: str) -> None:
        self._current = turn_id

    async def extract(self, turn_text: str) -> str:
        assert self._current is not None, "aim() the oracle at a turn first"
        records = []
        for claim in self.by_text.get(self._current, []):
            records.append(
                {
                    "subject": claim.subject_text,
                    "predicate": claim.predicate,
                    "object": claim.value,
                    "evidence_span": turn_text,
                    "valid_time_kind": "past" if claim.ended else "stated_now",
                    "polarity": "correction" if claim.corrects else "affirm",
                    "hedged": claim.hedged,
                }
            )
        return json.dumps({"beliefs": records})


def final_gold_values(run: Run) -> dict[tuple[str, str], str]:
    """(entity, attribute) -> the value true at the end of the stream."""
    latest: dict[tuple[str, str], dict[str, Any]] = {}
    for assertion in run.timeline.values():
        key = (assertion["entity"], assertion["attribute"])
        if key not in latest or assertion["valid_from"] >= latest[key]["valid_from"]:
            latest[key] = assertion
    return {key: _resolve_value(run, str(a["value"])) for key, a in latest.items()}


@dataclass
class ReplayResult:
    outcomes: Counter[str]
    history_violations: int
    unstated_final: int  # update slots whose final true value was never told
    update_slots: int
    update_slots_correct: int
    misses: list[dict[str, str]]


async def replay_gold(run: Run) -> ReplayResult:
    """Feed the oracle claims through the real writer and store, in turn order."""
    oracle = OracleExtractor(run)
    return await replay_stream(run, oracle, set(oracle.by_text))


async def replay_stream(
    run: Run, extractor: Any, turn_ids: set[str] | None = None
) -> ReplayResult:
    """Feed `turn_ids` (default: every turn) through the writer in turn order.

    `extractor` may offer `aim(turn_id)`; it is called before each turn so a
    cached or oracle extractor can answer for that turn.
    """
    store = TemporalMemoryStore(":memory:")
    writer = BeliefWriter(store, extractor)
    outcomes: Counter[str] = Counter()
    seen: dict[str, tuple[str, str, str]] = {}
    violations = 0
    last_count = 0
    try:
        for turn in run.turns:
            if turn_ids is not None and turn["turn_id"] not in turn_ids:
                continue
            if hasattr(extractor, "aim"):
                extractor.aim(turn["turn_id"])
            report = await writer.write_turn(
                turn_text=turn["text"],
                turn_id=turn["turn_id"],
                session_id=turn["session_id"],
                turn_time=_timestamp(turn["t"]),
            )
            outcomes.update(report.outcomes)
            rows = await store.query_historical_beliefs()
            if len(rows) < last_count:
                violations += 1
            last_count = len(rows)
            for row in rows:
                key = (row.subject, row.predicate, row.object)
                if seen.setdefault(row.record_id, key) != key:
                    violations += 1
            if not set(seen) <= {row.record_id for row in rows}:
                violations += 1
        return await _score_replay(run, store, outcomes, violations)
    finally:
        await store.close()


async def _score_replay(
    run: Run, store: TemporalMemoryStore, outcomes: Counter[str], violations: int
) -> ReplayResult:
    claimed = {c.assertion_id for c in run.gold if c.assertion_id}
    final = final_gold_values(run)
    active = await store.query_current_beliefs()
    by_slot: dict[tuple[str, str], set[str]] = {}
    for belief in active:
        by_slot.setdefault((belief.subject, belief.predicate), set()).add(
            belief.object.casefold()
        )
    final_assertion: dict[tuple[str, str], str] = {}
    for assertion in run.timeline.values():
        key = (assertion["entity"], assertion["attribute"])
        best = final_assertion.get(key)
        if best is None or assertion["valid_from"] >= run.timeline[best]["valid_from"]:
            final_assertion[key] = assertion["assertion_id"]
    update_slots: dict[tuple[str, str], GoldClaim] = {}
    unstated_final = 0
    for claim in run.gold:
        a = run.timeline.get(claim.assertion_id or "")
        key = (claim.entity, claim.attribute)
        if a and a.get("supersedes") in claimed and key not in update_slots:
            if final_assertion[key] in claimed:
                update_slots[key] = claim
            else:
                unstated_final += 1
                update_slots[key] = None  # type: ignore[assignment]
    update_slots = {k: v for k, v in update_slots.items() if v is not None}
    correct = 0
    misses: list[dict[str, str]] = []
    for (entity, attribute), claim in update_slots.items():
        want = final.get((entity, attribute), "").casefold()
        got: set[str] = set()
        for subject in claim.subjects:
            got |= by_slot.get((subject, claim.predicate), set())
        # The current answer must be exactly the gold value: a store that keeps
        # the replaced value current next to the new one is wrong, not right.
        if got == {want}:
            correct += 1
        else:
            misses.append(
                {
                    "entity": entity,
                    "attribute": attribute,
                    "want": want,
                    "got": ", ".join(sorted(got)),
                }
            )
    return ReplayResult(
        outcomes, violations, unstated_final, len(update_slots), correct, misses
    )


# --- CLI -------------------------------------------------------------------


def _generate_panel(
    split: str, horizon: str, count: int, out: Path, offset: int = 0
) -> list[Run]:
    from .lifesim.generate import generate

    runs = []
    for index, seed in enumerate(list(SPLITS[split])[offset : offset + count]):
        archetype = PANEL[index % len(PANEL)]
        directory = out / f"{seed}-{archetype}"
        generate(seed, archetype, horizon, directory)
        runs.append(load_run(directory))
    return runs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=["counts", "replay"])
    parser.add_argument(
        "--split", default="validation", choices=["dev", "tune", "validation"]
    )
    parser.add_argument("--horizon", default="1y")
    parser.add_argument("--count", type=int, default=12)
    parser.add_argument(
        "--out", help="folder for the generated runs (default: temporary)"
    )
    args = parser.parse_args(argv)

    with tempfile.TemporaryDirectory() as scratch:
        out = Path(args.out) if args.out else Path(scratch)
        runs = _generate_panel(args.split, args.horizon, args.count, out)
        total = count_panel(runs)
        print(
            json.dumps(
                {
                    "split": args.split,
                    "horizon": args.horizon,
                    "runs": len(runs),
                    **total,
                },
                indent=1,
            )
        )
        if args.command == "replay":
            results = [asyncio.run(replay_gold(run)) for run in runs]
            print(
                json.dumps(
                    {
                        "history_violations": sum(
                            r.history_violations for r in results
                        ),
                        "unstated_final": sum(r.unstated_final for r in results),
                        "update_slots": sum(r.update_slots for r in results),
                        "update_slots_correct": sum(
                            r.update_slots_correct for r in results
                        ),
                        "outcomes": dict(sum((r.outcomes for r in results), Counter())),
                        "misses": [m for r in results for m in r.misses][:20],
                    },
                    indent=1,
                )
            )
    return 0


if __name__ == "__main__":
    sys.exit(main())
