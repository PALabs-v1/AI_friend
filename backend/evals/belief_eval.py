"""Slice 7 eval harness: sampling, frozen gold matching, scoring, controls.

`prereg/slice-07.md` asks one question of the belief extractor: does it read a
user turn into the beliefs the lifesim generator says the turn states, well
enough to clear the approved floors. This module answers it and nothing else.

It makes no model call. An extractor is anything with `name` and
`async extract(turn_text) -> str` (the `BeliefExtractor` protocol); the
extractor under test is injected, and the tests inject fakes. The only CLI
commands that reach a real model are `timing` (20 calls, nothing scored) and
`score` (a seeded subsample); both are refused without `--approved-by` (D-075).

Frozen matching rules (written before any model run; changing one after the
first real run voids that run):

* Subject: the record's subject normalizes (`normalize_subject`) to one of the
  gold claim's accepted subjects (`user`; `person:<name>`; `user.<relation>`).
* Predicate: equal after casefold and spaces to underscores.
* Value: equal after `normalize_value` (casefold, punctuation to space,
  leading article dropped, spaces collapsed), or one is a whole-word run of
  the other ("Oslo" and "Oslo Norway" match; "Os" and "Oslo" do not).
* The time kind and polarity are not part of the match; they act through the
  writer and are scored by the replay (current value on updated slots).
* A failed turn recalls nothing and stays in every denominator.

Sampling: every turn with a gold slot claim, plus two seeded non-claim user
turns per claim turn, weighted so the non-claim turns stand for all of them.
Turns whose only slot claims are kinds the predicate list cannot represent
(person status or relation, belief stance) are in neither group.

Run from `backend/`:  python -m evals.belief_eval plan|controls --split tune --horizon 6m --count 12
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import random
import re
import sys
import tempfile
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from app.cognitive.belief_writer import (
    ExtractedBelief,
    ExtractionError,
    Failed,
    FailureReason,
    load_predicates,
    normalize_subject,
    parse_extraction,
)

from . import belief_gold as gold
from .belief_gold import GoldClaim, Run

SCHEMA_VERSION = 1
VOCABULARY = frozenset(load_predicates())
NOISE_PER_CLAIM_TURN = 2
BOOTSTRAP_RESAMPLES = 2000
CALL_CEILING = 14_400  # D-065: stop and ask above this

# Approved floors (D-065). Precision also needs the human audit.
FLOORS = {
    "failure_rate_max": 0.02,
    "recall_lower_min": 0.65,
    "supported_precision_lower_min": 0.85,
    "update_value_lower_min": 0.55,
    "history_preserved": 1.0,
    "shuffled_recall_max": 0.10,
}


class Extractor(Protocol):
    name: str

    async def extract(self, turn_text: str) -> str: ...


# --- matching --------------------------------------------------------------

_ARTICLE = re.compile(r"^(?:the|a|an)\s+")
_PUNCT = re.compile(r"[^\w\s]|_")


def normalize_value(text: str) -> str:
    cleaned = _PUNCT.sub(" ", text.casefold())
    cleaned = " ".join(cleaned.split())
    return _ARTICLE.sub("", cleaned)


def _contains_run(whole: str, part: str) -> bool:
    return bool(part) and f" {part} " in f" {whole} "


def values_match(a: str, b: str) -> bool:
    x, y = normalize_value(a), normalize_value(b)
    if not x or not y:
        return False
    return x == y or _contains_run(x, y) or _contains_run(y, x)


def in_vocabulary(record: ExtractedBelief) -> bool:
    """Precision counts frozen-list predicates only (prereg rule 4). The writer
    stores anything else as `other`, which never supersedes."""
    return record.predicate.casefold().replace(" ", "_") in VOCABULARY


def record_matches(record: ExtractedBelief, claim: GoldClaim) -> bool:
    subject = normalize_subject(record.subject)
    if subject is None or subject[0] not in claim.subjects:
        return False
    if record.predicate.casefold().replace(" ", "_") != claim.predicate:
        return False
    return values_match(record.object, claim.value)


# --- sampling --------------------------------------------------------------


@dataclass
class Sample:
    run: Run
    claim_ids: list[str]
    noise_ids: list[str]
    noise_weight: float  # how many non-claim turns each sampled one stands for

    @property
    def turn_ids(self) -> list[str]:
        wanted = set(self.claim_ids) | set(self.noise_ids)
        return [t["turn_id"] for t in self.run.turns if t["turn_id"] in wanted]


def sample_run(run: Run, seed: int | str = 0) -> Sample:
    claim_ids = {c.turn_id for c in run.gold}
    unmapped = {turn for turn, _ in gold.unmapped_slot_assertions(run)}
    pool = [
        t["turn_id"]
        for t in run.turns
        if t.get("speaker", "user") == "user"
        and t["turn_id"] not in claim_ids
        and t["turn_id"] not in unmapped
    ]
    want = min(NOISE_PER_CLAIM_TURN * len(claim_ids), len(pool))
    rng = random.Random(f"{seed}:{run.seed}:noise")
    noise = sorted(rng.sample(pool, want)) if want else []
    weight = len(pool) / len(noise) if noise else 0.0
    order = {t["turn_id"]: i for i, t in enumerate(run.turns)}
    return Sample(
        run=run,
        claim_ids=sorted(claim_ids, key=order.__getitem__),
        noise_ids=sorted(noise, key=order.__getitem__),
        noise_weight=weight,
    )


def subsample(sample: Sample, fraction: float, seed: int = 0) -> Sample:
    """Keep the same fraction of claim turns and of noise turns, seeded.

    The noise weight is restated so a kept noise turn still stands for the
    right number of turns relative to a kept claim turn.
    """
    if not 0 < fraction <= 1:
        raise ValueError(f"fraction must be in (0, 1], got {fraction}")
    rng = random.Random(f"sub:{seed}:{sample.run.seed}")

    def pick(ids: list[str]) -> list[str]:
        want = max(1, round(len(ids) * fraction)) if ids else 0
        chosen = set(rng.sample(ids, want))
        return [i for i in ids if i in chosen]

    claim, noise = pick(sample.claim_ids), pick(sample.noise_ids)
    weight = 0.0
    if noise and claim:
        pool = sample.noise_weight * len(sample.noise_ids)
        weight = (pool / len(noise)) / (len(sample.claim_ids) / len(claim))
    return Sample(sample.run, claim, noise, weight)


def project_calls(samples: list[Sample]) -> dict[str, Any]:
    """Calls per arm. Variant B adds one verifier call per turn that yields records."""
    turns = sum(len(s.claim_ids) + len(s.noise_ids) for s in samples)
    return {
        "claim_turns": sum(len(s.claim_ids) for s in samples),
        "noise_turns": sum(len(s.noise_ids) for s in samples),
        "calls_variant_a": turns,
        "calls_variant_b_max": turns * 2,
        "ceiling": CALL_CEILING,
        "over_ceiling_if_both_arms": turns * 3 > CALL_CEILING,
    }


# --- predictions -----------------------------------------------------------


@dataclass
class Prediction:
    turn_id: str
    raw: str | None = None
    failure: str | None = None  # a FailureReason value when the call itself failed


class BudgetExceededError(RuntimeError):
    pass


async def predict(
    sample: Sample,
    extractor: Extractor,
    *,
    max_calls: int | None = None,
    on_turn: Callable[[str, Prediction], None] | None = None,
    counter: list[int] | None = None,
) -> dict[str, Prediction]:
    """Ask the extractor about every sampled turn, one at a time, in turn order."""
    text_of = {t["turn_id"]: t["text"] for t in sample.run.turns}
    out: dict[str, Prediction] = {}
    done = counter if counter is not None else [0]
    for turn_id in sample.turn_ids:
        if max_calls is not None and done[0] >= max_calls:
            raise BudgetExceededError(f"call budget {max_calls} reached")
        done[0] += 1
        if hasattr(extractor, "aim"):
            extractor.aim(turn_id)
        try:
            raw = await extractor.extract(text_of[turn_id])
            prediction = Prediction(turn_id, raw=raw)
        except ExtractionError as error:
            prediction = Prediction(turn_id, failure=error.reason.value)
        except Exception:  # one bad call never ends the run
            prediction = Prediction(turn_id, failure=FailureReason.LLM_ERROR.value)
        out[turn_id] = prediction
        if on_turn:
            on_turn(turn_id, prediction)
    return out


class CachedExtractor:
    """Replays stored predictions through the real writer, one turn at a time."""

    def __init__(self, predictions: dict[str, Prediction], name: str = "cached"):
        self.name = name
        self.predictions = predictions
        self._current: str | None = None

    def aim(self, turn_id: str) -> None:
        self._current = turn_id

    async def extract(self, turn_text: str) -> str:
        assert self._current is not None
        prediction = self.predictions[self._current]
        if prediction.failure:
            raise ExtractionError(FailureReason(prediction.failure))
        return prediction.raw or ""


# --- scoring ---------------------------------------------------------------


@dataclass
class ParsedTurn:
    records: list[ExtractedBelief]
    failure: str | None


def parse_prediction(prediction: Prediction, turn_text: str) -> ParsedTurn:
    if prediction.failure:
        return ParsedTurn([], prediction.failure)
    result = parse_extraction(prediction.raw or "", turn_text)
    if isinstance(result, Failed):
        return ParsedTurn([], result.reason.value)
    return ParsedTurn(list(result.records), None)


@dataclass
class RunScore:
    seed: int
    assertions: int = 0
    assertions_recalled: int = 0
    claim_turns: int = 0
    noise_turns: int = 0
    claim_failed: int = 0
    noise_failed: int = 0
    failures: Counter[str] = field(default_factory=Counter)
    emitted_claim: int = 0  # in-vocabulary records on claim turns
    matched_claim: int = 0
    emitted_noise: int = 0
    noise_weight: float = 0.0
    out_of_vocabulary: int = 0  # records stored as `other`; not in precision
    update_slots: int = 0
    update_correct: int = 0
    unstated_final: int = 0
    history_violations: int = 0
    unmatched: list[dict[str, Any]] = field(default_factory=list)
    misses: list[dict[str, str]] = field(default_factory=list)
    outcomes: Counter[str] = field(default_factory=Counter)


def _assertion_key(claim: GoldClaim) -> tuple[str, ...]:
    return (claim.assertion_id or f"{claim.turn_id}|{claim.predicate}|{claim.value}",)


def score_run(
    sample: Sample,
    predictions: dict[str, Prediction],
    *,
    gold_source: dict[str, list[ExtractedBelief]] | None = None,
) -> RunScore:
    """Score one run's predictions. `gold_source` swaps whose records each turn
    is compared against (the shuffled control)."""
    run = sample.run
    text_of = {t["turn_id"]: t["text"] for t in run.turns}
    parsed = {
        turn_id: parse_prediction(predictions[turn_id], text_of[turn_id])
        for turn_id in sample.turn_ids
    }
    records_for = (
        gold_source
        if gold_source is not None
        else {k: v.records for k, v in parsed.items()}
    )
    score = RunScore(seed=run.seed, noise_weight=sample.noise_weight)
    by_turn: dict[str, list[GoldClaim]] = {}
    for claim in run.gold:
        by_turn.setdefault(claim.turn_id, []).append(claim)

    recalled: dict[tuple[str, ...], bool] = {}
    for turn_id in sample.claim_ids:
        score.claim_turns += 1
        if parsed[turn_id].failure:
            score.claim_failed += 1
            score.failures[parsed[turn_id].failure or ""] += 1
        records = records_for.get(turn_id, [])
        for claim in by_turn.get(turn_id, []):
            hit = any(record_matches(r, claim) for r in records)
            key = _assertion_key(claim)
            recalled[key] = recalled.get(key, False) or hit
        for record in records:
            if not in_vocabulary(record):
                score.out_of_vocabulary += 1
                continue
            score.emitted_claim += 1
            if any(record_matches(record, c) for c in by_turn.get(turn_id, [])):
                score.matched_claim += 1
            else:
                score.unmatched.append(
                    _unmatched_row(run, turn_id, text_of, record, "claim")
                )
    for turn_id in sample.noise_ids:
        score.noise_turns += 1
        if parsed[turn_id].failure:
            score.noise_failed += 1
            score.failures[parsed[turn_id].failure or ""] += 1
        for record in records_for.get(turn_id, []):
            if not in_vocabulary(record):
                score.out_of_vocabulary += 1
                continue
            score.emitted_noise += 1
            score.unmatched.append(
                _unmatched_row(run, turn_id, text_of, record, "noise")
            )
    score.assertions = len(recalled)
    score.assertions_recalled = sum(recalled.values())
    return score


def _unmatched_row(
    run: Run,
    turn_id: str,
    text_of: dict[str, str],
    record: ExtractedBelief,
    stratum: str,
) -> dict[str, Any]:
    return {
        "key": f"{run.seed}:{turn_id}:{record.subject}|{record.predicate}|{record.object}",
        "stratum": stratum,
        "run_seed": run.seed,
        "turn_id": turn_id,
        "turn_text": text_of[turn_id],
        "subject": record.subject,
        "predicate": record.predicate,
        "object": record.object,
    }


async def score_replay(
    sample: Sample, predictions: dict[str, Prediction], score: RunScore
) -> None:
    """Drive the real writer with the stored predictions; fill the store-level fields."""
    result = await gold.replay_stream(
        sample.run, CachedExtractor(predictions), set(sample.turn_ids)
    )
    score.update_slots = result.update_slots
    score.update_correct = result.update_slots_correct
    score.unstated_final = result.unstated_final
    score.history_violations = result.history_violations
    score.misses = result.misses
    score.outcomes = result.outcomes


# --- aggregation -----------------------------------------------------------


def cluster_bootstrap(
    pairs: list[tuple[float, float]], seed: int = 0, n: int = BOOTSTRAP_RESAMPLES
) -> dict[str, float | None]:
    """Pooled ratio over clusters with a percentile 95% interval.

    `pairs` is (numerator, denominator) per persona. Resamples whole personas.
    """
    total_den = sum(d for _, d in pairs)
    if not pairs or total_den == 0:
        return {"value": None, "lower": None, "upper": None}
    rng = random.Random(f"boot:{seed}")
    values = []
    for _ in range(n):
        draw = [pairs[rng.randrange(len(pairs))] for _ in pairs]
        den = sum(d for _, d in draw)
        if den:
            values.append(sum(x for x, _ in draw) / den)
    values.sort()
    return {
        "value": sum(x for x, _ in pairs) / total_den,
        "lower": values[int(0.025 * (len(values) - 1))],
        "upper": values[int(0.975 * (len(values) - 1))],
    }


def aggregate(scores: list[RunScore], seed: int = 0) -> dict[str, Any]:
    recall = cluster_bootstrap(
        [(s.assertions_recalled, s.assertions) for s in scores], seed
    )
    update = cluster_bootstrap(
        [(s.update_correct, s.update_slots) for s in scores], seed
    )
    # Failure rate is design weighted: a sampled non-claim turn stands for many.
    fail_pairs = [
        (
            s.claim_failed + s.noise_failed * s.noise_weight,
            s.claim_turns + s.noise_turns * s.noise_weight,
        )
        for s in scores
    ]
    failure = cluster_bootstrap(fail_pairs, seed)
    emitted_w = sum(s.emitted_claim + s.emitted_noise * s.noise_weight for s in scores)
    matched_w = sum(s.matched_claim for s in scores)
    unmatched_claim = sum(s.emitted_claim - s.matched_claim for s in scores)
    unmatched_noise_w = sum(s.emitted_noise * s.noise_weight for s in scores)
    return {
        "personas": len(scores),
        "recall": recall,
        "failure_rate": failure,
        "failures_by_reason": dict(sum((s.failures for s in scores), Counter())),
        "records_emitted_weighted": emitted_w,
        "records_label_matched_weighted": matched_w,
        "label_matched_share": (matched_w / emitted_w) if emitted_w else None,
        "out_of_vocabulary_records": sum(s.out_of_vocabulary for s in scores),
        "unmatched_claim_records": unmatched_claim,
        "unmatched_noise_records_weighted": unmatched_noise_w,
        "update_value": update,
        "update_slots": sum(s.update_slots for s in scores),
        "unstated_final_excluded": sum(s.unstated_final for s in scores),
        "history_violations": sum(s.history_violations for s in scores),
        "writer_outcomes": dict(sum((s.outcomes for s in scores), Counter())),
    }


def check_floors(
    summary: dict[str, Any], shuffled_recall: float | None
) -> dict[str, Any]:
    """Mechanical pass/fail against the approved floors. Precision is pending the audit."""

    def passes(value: float | None, floor: float, upper: bool) -> bool | None:
        if value is None:
            return None
        return value <= floor if upper else value >= floor

    return {
        "failure_rate": passes(
            summary["failure_rate"]["value"], FLOORS["failure_rate_max"], True
        ),
        "recall_lower": passes(
            summary["recall"]["lower"], FLOORS["recall_lower_min"], False
        ),
        "update_value_lower": passes(
            summary["update_value"]["lower"], FLOORS["update_value_lower_min"], False
        ),
        "history_preserved": summary["history_violations"] == 0,
        "shuffled_recall": passes(shuffled_recall, FLOORS["shuffled_recall_max"], True),
        "supported_precision_lower": None,  # needs the human audit of unmatched records
    }


# --- precision audit -------------------------------------------------------


def audit_sample(
    scores: list[RunScore], size: int = 100, seed: int = 0
) -> list[dict[str, Any]]:
    """Seeded sample of unmatched records, shown with the turn text and nothing else.

    Rows keep their stratum privately in `stratum`; the rater file strips it.
    Fewer than `size` unmatched records: all of them.
    """
    rows = [row for s in scores for row in s.unmatched]
    rows.sort(key=lambda r: r["key"])
    if len(rows) <= size:
        return rows
    return random.Random(f"audit:{seed}").sample(rows, size)


def rater_view(rows: list[dict[str, Any]]) -> list[dict[str, str]]:
    return [
        {
            "key": r["key"],
            "turn_text": r["turn_text"],
            "claimed": f"{r['subject']} / {r['predicate']} / {r['object']}",
            "supported": "",
        }
        for r in rows
    ]


def precision_estimate(
    scores: list[RunScore], labels: dict[str, bool], rows: list[dict[str, Any]]
) -> dict[str, Any]:
    """Supported precision = (label-matched + supported share of unmatched) / emitted.

    The supported share is estimated per stratum (claim turns, non-claim turns)
    from the audited rows, then scaled to that stratum's weighted size.
    """
    emitted_w = sum(s.emitted_claim + s.emitted_noise * s.noise_weight for s in scores)
    if emitted_w == 0:
        return {"value": None, "note": "no records emitted"}
    matched_w = sum(s.matched_claim for s in scores)
    sizes = {
        "claim": sum(s.emitted_claim - s.matched_claim for s in scores),
        "noise": sum(s.emitted_noise * s.noise_weight for s in scores),
    }
    if sum(sizes.values()) == 0:
        return {"value": None, "note": "no unmatched records; reported, not a pass"}
    stratum_of = {r["key"]: r["stratum"] for r in rows}
    supported_w = 0.0
    for stratum, size in sizes.items():
        graded = [
            labels[k] for k, st in stratum_of.items() if st == stratum and k in labels
        ]
        if size and not graded:
            return {"value": None, "note": f"no audited records in stratum {stratum}"}
        if graded:
            supported_w += size * (sum(graded) / len(graded))
    return {"value": (matched_w + supported_w) / emitted_w, "audited": len(labels)}


# --- controls --------------------------------------------------------------


def shuffled_source(
    sample: Sample, predictions: dict[str, Prediction], seed: int = 0
) -> dict[str, list[ExtractedBelief]]:
    """Each turn is compared with the records another sampled turn produced."""
    text_of = {t["turn_id"]: t["text"] for t in sample.run.turns}
    ids = sample.turn_ids
    if len(ids) < 2:
        return {}
    offset = random.Random(f"shuffle:{seed}:{sample.run.seed}").randrange(1, len(ids))
    parsed = {i: parse_prediction(predictions[i], text_of[i]).records for i in ids}
    return {ids[k]: parsed[ids[(k + offset) % len(ids)]] for k in range(len(ids))}


class NoisyExtractor:
    """Wraps an extractor and damages its answers, seeded. For control runs only."""

    def __init__(
        self,
        inner: Any,
        *,
        drop: float = 0.3,
        wrong_value: float = 0.1,
        fail: float = 0.0,
        seed: int = 0,
    ):
        self.inner = inner
        self.drop, self.wrong_value, self.fail = drop, wrong_value, fail
        self.rng = random.Random(f"noisy:{seed}")
        self.name = f"noisy({inner.name})"

    def aim(self, turn_id: str) -> None:
        if hasattr(self.inner, "aim"):
            self.inner.aim(turn_id)

    async def extract(self, turn_text: str) -> str:
        if self.rng.random() < self.fail:
            raise ExtractionError(FailureReason.TIMEOUT)
        data = json.loads(await self.inner.extract(turn_text))
        kept = []
        for record in data.get("beliefs", []):
            if self.rng.random() < self.drop:
                continue
            if self.rng.random() < self.wrong_value:
                record = {**record, "object": record["object"] + " elsewhere"}
            kept.append(record)
        return json.dumps({"beliefs": kept})


# --- driver ----------------------------------------------------------------


async def evaluate(
    runs: list[Run],
    extractor_for: Callable[[Run], Extractor],
    *,
    seed: int = 0,
    max_calls: int | None = None,
    on_turn: Callable[[str, Prediction], None] | None = None,
    with_shuffled: bool = True,
    samples: list[Sample] | None = None,
    with_replay: bool = True,
) -> dict[str, Any]:
    """Predict, score, replay and aggregate. `extractor_for` builds one extractor per run.

    `with_replay=False` is for a subsample: replaying a stream with turns
    missing would count every unasked update as wrong, so the store-level
    results are reported as absent.
    """
    if samples is None:
        samples = [sample_run(run, seed) for run in runs]
    asked: list[dict[str, Any]] = []
    calls = [0]
    scores: list[RunScore] = []
    shuffled_scores: list[RunScore] = []
    for sample in samples:
        extractor = extractor_for(sample.run)
        predictions = await predict(
            sample, extractor, max_calls=max_calls, on_turn=on_turn, counter=calls
        )
        asked.extend(
            {
                "run_seed": sample.run.seed,
                "turn_id": turn_id,
                "raw": prediction.raw,
                "failure": prediction.failure,
            }
            for turn_id, prediction in predictions.items()
        )
        score = score_run(sample, predictions)
        if with_replay:
            await score_replay(sample, predictions, score)
        scores.append(score)
        if with_shuffled:
            shuffled_scores.append(
                score_run(
                    sample,
                    predictions,
                    gold_source=shuffled_source(sample, predictions, seed),
                )
            )
    summary = aggregate(scores, seed)
    shuffled = (
        aggregate(shuffled_scores, seed)["recall"]["value"] if with_shuffled else None
    )
    floors = check_floors(summary, shuffled)
    if not with_replay:
        summary["history_violations"] = None
        floors["history_preserved"] = floors["update_value_lower"] = None
    return {
        "predictions": asked,
        "schema_version": SCHEMA_VERSION,
        "calls_made": calls[0],
        "sample": project_calls(samples),
        "summary": summary,
        "shuffled_recall": shuffled,
        "floors": floors,
        "scores": scores,
        "samples": samples,
    }


def record_of(result: dict[str, Any], **meta: Any) -> dict[str, Any]:
    """The JSON-safe run record (no per-turn text)."""
    return {
        **meta,
        "schema_version": result["schema_version"],
        "calls_made": result["calls_made"],
        "sample": result["sample"],
        "summary": result["summary"],
        "shuffled_recall": result["shuffled_recall"],
        "floors": result["floors"],
    }


# --- timing run ------------------------------------------------------------

TIMING_TURNS = 20


async def run_timing(
    runs: list[Run],
    extractor: Any,
    *,
    turns: int = TIMING_TURNS,
    seed: int = 0,
    log: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Time `turns` seeded extractor calls. Nothing is scored against gold.

    Keeps each raw reply (truncated) so the first real outputs can be read.
    Reports seconds per call and the hours the planned arms would take at that
    pace, so the 14,400-call ceiling can be judged against real speed.
    """
    import time

    pool = [
        (sample.run, turn_id)
        for sample in (sample_run(r, seed) for r in runs)
        for turn_id in sample.turn_ids
    ]
    picked = random.Random(f"timing:{seed}").sample(pool, min(turns, len(pool)))
    rows: list[dict[str, Any]] = []
    for index, (run, turn_id) in enumerate(picked, start=1):
        text = next(t["text"] for t in run.turns if t["turn_id"] == turn_id)
        started = time.monotonic()
        prediction = Prediction(turn_id)
        try:
            prediction.raw = await extractor.extract(text)
        except ExtractionError as error:
            prediction.failure = error.reason.value
        seconds = time.monotonic() - started
        parsed = parse_prediction(prediction, text)
        row = {
            "n": index,
            "run_seed": run.seed,
            "turn_id": turn_id,
            "seconds": round(seconds, 2),
            "failure": parsed.failure,
            "records": len(parsed.records),
            "raw": (prediction.raw or "")[:2000],
        }
        rows.append(row)
        if log:
            log(
                f"{index}/{len(picked)} {seconds:.1f}s failure={parsed.failure} "
                f"records={row['records']}"
            )
    secs = sorted(r["seconds"] for r in rows)
    median = secs[len(secs) // 2] if secs else 0.0
    plan = project_calls([sample_run(r, seed) for r in runs])
    # The first call pays the one-off model load, so it is left out of the
    # per-call cost that the projection multiplies by thousands.
    steady = [r["seconds"] for r in rows[1:]] or secs
    per_call = sum(steady) / len(steady) if steady else 0.0
    return {
        "calls": len(rows),
        "failures": Counter(r["failure"] for r in rows if r["failure"]),
        "first_call_seconds": rows[0]["seconds"] if rows else 0.0,
        "seconds": {
            "mean": round(per_call, 2),
            "median": median,
            "p90": secs[int(0.9 * (len(secs) - 1))] if secs else 0.0,
            "max": secs[-1] if secs else 0.0,
        },
        "projected_hours": {
            "tune_variant_a": round(plan["calls_variant_a"] * per_call / 3600, 2),
            "tune_variant_b_max": round(
                plan["calls_variant_b_max"] * per_call / 3600, 2
            ),
        },
        "plan": plan,
        "rows": rows,
    }


# --- sampled scoring run ---------------------------------------------------

SCORE_MAX_TURNS = 600


def prompt_fingerprint() -> str:
    """Identifies the extraction prompt a run used."""
    from app.cognitive.belief_extractor import build_extract_prompt

    return hashlib.sha256(build_extract_prompt("").encode()).hexdigest()[:16]


async def score_sampled(
    runs: list[Run],
    extractor_for: Callable[[Run], Extractor],
    *,
    turns: int,
    seed: int = 0,
    on_turn: Callable[[str, Prediction], None] | None = None,
) -> dict[str, Any]:
    """Score about `turns` seeded turns. Recall and label match only: nothing on
    stored values, and unmatched records are listed, not judged."""
    full = [sample_run(run, seed) for run in runs]
    size = sum(len(s.claim_ids) + len(s.noise_ids) for s in full)
    fraction = min(1.0, turns / size) if size else 1.0
    result = await evaluate(
        runs,
        extractor_for,
        seed=seed,
        samples=[subsample(s, fraction, seed) for s in full],
        with_replay=False,
        on_turn=on_turn,
        max_calls=SCORE_MAX_TURNS,
    )
    record = record_of(result)
    record["predictions"] = result["predictions"]
    record["unmatched"] = [row for s in result["scores"] for row in s.unmatched]
    record["prompt_sha"] = prompt_fingerprint()
    return record


# --- CLI -------------------------------------------------------------------


def _controls(runs: list[Run], seed: int) -> dict[str, Any]:
    def oracle(run: Run) -> Extractor:
        return gold.OracleExtractor(run)  # type: ignore[return-value]

    def noisy(run: Run) -> Extractor:
        return NoisyExtractor(gold.OracleExtractor(run), seed=seed)  # type: ignore[arg-type]

    out = {}
    for label, factory in (("oracle", oracle), ("noisy", noisy)):
        result = asyncio.run(evaluate(runs, factory, seed=seed))
        out[label] = record_of(result, arm=label)
    return out


def _model_cli(args: argparse.Namespace) -> int:
    """The only paths that reach a model. Refused without a decision id, URL and model."""
    import datetime

    if not (args.approved_by and args.ollama_url and args.model):
        print(
            f"refused: {args.command} calls a real model. Pass --approved-by <id>, "
            "--ollama-url and --model.",
            file=sys.stderr,
        )
        return 2
    limit = TIMING_TURNS if args.command == "timing" else SCORE_MAX_TURNS
    if args.turns > limit:
        print(f"refused: {args.command} is at most {limit} turns", file=sys.stderr)
        return 2
    from app.cognitive.belief_extractor import LLMBeliefExtractor
    from app.llm.ollama_client import OllamaClient

    def log(line: str) -> None:
        now = datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds")
        stamped = f"{now} slice7-{args.command} {line}"
        print(stamped, flush=True)
        if args.log:
            with open(args.log, "a", encoding="utf-8") as fh:
                fh.write(stamped + "\n")

    async def go(runs: list[Run]) -> dict[str, Any]:
        client = OllamaClient(base_url=args.ollama_url, model=args.model)
        try:
            extractor = LLMBeliefExtractor(
                client, variant=args.variant, model=args.model
            )
            if args.command == "timing":
                return await run_timing(
                    runs, extractor, turns=args.turns, seed=args.seed, log=log
                )
            done = [0]

            def progress(turn_id: str, prediction: Prediction) -> None:
                done[0] += 1
                if done[0] % 10 == 0:
                    log(f"{done[0]} of about {args.turns} turns")

            return await score_sampled(
                runs,
                lambda run: extractor,
                turns=args.turns,
                seed=args.seed,
                on_turn=progress,
            )
        finally:
            await client.close()

    with tempfile.TemporaryDirectory() as scratch:
        runs = gold._generate_panel(
            args.split, args.horizon, args.count, Path(scratch), args.offset
        )
        result = asyncio.run(go(runs))
    result.update(
        seeds=[r.seed for r in runs],
        approved_by=args.approved_by,
        model=args.model,
        variant=args.variant,
        split=args.split,
        horizon=args.horizon,
    )
    text = json.dumps(result, indent=1, default=str)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    if args.command == "score":
        kept = ("summary", "shuffled_recall", "sample", "calls_made", "prompt_sha")
        print(json.dumps({k: result[k] for k in kept}, indent=1, default=str))
    else:
        print(text)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=["plan", "controls", "timing", "score"])
    parser.add_argument(
        "--split", default="tune", choices=["dev", "tune", "validation"]
    )
    parser.add_argument("--horizon", default="6m")
    parser.add_argument("--count", type=int, default=12)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--out", help="write the JSON record here")
    parser.add_argument("--approved-by", help="decision id that approved model calls")
    parser.add_argument("--ollama-url", help="Ollama base URL for the timing run")
    parser.add_argument("--model", help="model tag for the timing run")
    parser.add_argument("--variant", choices=["A", "B"], default="A")
    parser.add_argument("--turns", type=int, default=TIMING_TURNS)
    parser.add_argument("--offset", type=int, default=0, help="skip this many seeds")
    parser.add_argument("--log", help="progress log file for the timing run")
    args = parser.parse_args(argv)
    if args.command in ("timing", "score"):
        return _model_cli(args)

    with tempfile.TemporaryDirectory() as scratch:
        runs = gold._generate_panel(args.split, args.horizon, args.count, Path(scratch))
        samples = [sample_run(run, args.seed) for run in runs]
        payload: dict[str, Any] = {
            "split": args.split,
            "horizon": args.horizon,
            "seeds": [r.seed for r in runs],
            "plan": project_calls(samples),
        }
        if args.command == "controls":
            payload["controls"] = _controls(runs, args.seed)
    text = json.dumps(payload, indent=1, default=str)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
