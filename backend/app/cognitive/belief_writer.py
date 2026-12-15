"""Slice 7: write the persistent facts a user turn states into `TemporalMemoryStore`.

The latent step (a model reading one turn and naming candidate assertions) is
injected as a `BeliefExtractor` and is not part of this module. Everything
after it is deterministic and lives here: schema and evidence-span checks,
subject and predicate normalization, time-expression resolution, derived
confidence, record ids, conflict handling and the failure record. The design
and its pass rules are `docs/brain-v4/prereg/slice-07.md`.

Choices this module makes where that plan left an item open (each is pinned
by a test in `tests/test_belief_writer.py`):

* A `past` statement is never written (`skipped_past`). The store has no
  closed-row insert, and a past fact must not become the active value.
* An update that would start before the active belief it supersedes is not
  written either (`skipped_out_of_order`), instead of raising
  `InvalidIntervalError` from the store.
* Confidence is derived (0.9 plain, 0.6 hedged, 0.5 for `other`), never taken
  from the model. A hedged value over a plain one therefore classifies as a
  CONFLICT (both rows DISPUTED), because `classify_contradiction` needs the
  new confidence to be at least the old one to call it an UPDATE.
* A `future` statement is written as an update at its resolved time, but the
  store's default current query ignores validity time, so until slice 8 reads
  with an explicit time it takes effect at once.
* The source turn rides in the `provenance` string (D-059); no schema change.

Nothing here deletes or overwrites a belief row: every transition goes through
`TemporalMemoryStore.apply_contradiction` or `store_belief`.
"""

from __future__ import annotations

import asyncio
import calendar
import hashlib
import json
import logging
import re
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import Literal, Protocol
from urllib.parse import quote, unquote

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ..measure_trace import trace
from ..state.memory_records import (
    BeliefRecord,
    ContradictionDecision,
    DuplicateRecordError,
    InvalidIntervalError,
    MemoryStoreError,
    classify_contradiction,
)
from ..state.temporal_store import TemporalMemoryStore
from .json_extract import extract_json_blocks

_logger = logging.getLogger(__name__)

PREDICATES_PATH = Path(__file__).with_name("belief_predicates.json")
MAX_RECORDS_PER_TURN = 20
MAX_OBJECT_CHARS = 200
EXCERPT_CHARS = 200

CONFIDENCE_PLAIN = 0.9
CONFIDENCE_HEDGED = 0.6
CONFIDENCE_OTHER = 0.5


class FailureReason(StrEnum):
    """Why a turn, or one record of it, produced no belief."""

    NO_JSON = "no_json"
    NOT_OBJECT = "not_object"
    SCHEMA_VIOLATION = "schema_violation"
    SPAN_NOT_IN_TURN = "span_not_in_turn"
    UNKNOWN_SUBJECT_FORM = "unknown_subject_form"
    LLM_ERROR = "llm_error"
    TIMEOUT = "timeout"
    ROLE_NOT_COMMITTABLE = "role_not_committable"


class ExtractionError(Exception):
    """Raised by an extractor to name a closed failure reason."""

    def __init__(self, reason: FailureReason, detail: str = "") -> None:
        super().__init__(f"{reason.value}: {detail}" if detail else reason.value)
        self.reason = reason
        self.detail = detail


class BeliefExtractor(Protocol):
    """Reads one user turn and returns the raw model reply (a JSON object)."""

    name: str

    async def extract(self, turn_text: str) -> str: ...


class ExtractedBelief(BaseModel):
    """One element of the model's `{"beliefs": [...]}` reply."""

    model_config = ConfigDict(extra="ignore")

    subject: str = Field(min_length=1)
    predicate: str = Field(min_length=1)
    object: str = Field(min_length=1, max_length=MAX_OBJECT_CHARS)
    evidence_span: str = Field(min_length=1)
    valid_time_kind: Literal["stated_now", "past", "future", "unspecified"]
    valid_from_expr: str | None = None
    polarity: Literal["affirm", "correction"] = "affirm"
    hedged: bool = False
    confidence: float | None = None


@dataclass(frozen=True)
class Rejection:
    reason: FailureReason
    detail: str


@dataclass(frozen=True)
class Extracted:
    records: list[ExtractedBelief]
    rejected: list[Rejection] = field(default_factory=list)


@dataclass(frozen=True)
class Failed:
    reason: FailureReason
    excerpt: str = ""


@dataclass
class WriteReport:
    """What one turn did. Every outcome is counted; none is silent."""

    turn_id: str
    outcomes: Counter[str] = field(default_factory=Counter)
    failed: Failed | None = None
    rejected: list[Rejection] = field(default_factory=list)


# --- predicates ------------------------------------------------------------


def load_predicates(path: Path = PREDICATES_PATH) -> dict[str, dict[str, str | None]]:
    return json.loads(path.read_text(encoding="utf-8"))["predicates"]


# --- subjects --------------------------------------------------------------

_SELF = {"user", "i", "me", "myself", "my", "self"}
_RELATION = re.compile(r"^(?:my|the user's|user's)\s+(.+)$")


def _clean_words(text: str, max_words: int) -> list[str] | None:
    words = text.replace("_", " ").split()
    if not words or len(words) > max_words:
        return None
    for word in words:
        if not all(ch.isalpha() or ch in "'-." for ch in word):
            return None
        if not word[0].isalpha():
            return None
    return words


def normalize_subject(raw: str) -> tuple[str, str] | None:
    """Return (subject, subject_kind), or None for an unknown form.

    `user`, `user.<relation>` or `person:<name>`. No alias merging: "my sister"
    and "Kavya" stay two subjects (slice 7 has no labels to measure it).
    """
    text = " ".join(raw.casefold().split())
    if text in _SELF:
        return "user", "user"
    match = _RELATION.match(text)
    if match:
        words = _clean_words(match.group(1), 3)
        if words is None:
            return None
        return "user." + "_".join(words), "third_party"
    words = _clean_words(text, 3)
    if words is None:
        return None
    return "person:" + " ".join(words), "third_party"


# --- time ------------------------------------------------------------------

_NUMBER_WORDS = {
    "a": 1,
    "an": 1,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
}
_MONTHS = {
    name.casefold(): index for index, name in enumerate(calendar.month_name) if name
} | {name.casefold(): index for index, name in enumerate(calendar.month_abbr) if name}
_COUNT = r"(\d{1,3}|" + "|".join(_NUMBER_WORDS) + r")"
_AGO = re.compile(rf"^{_COUNT} (day|week|month|year)s? ago$")
_AHEAD = re.compile(rf"^in {_COUNT} (day|week|month|year)s?$")
_LAST_NEXT = re.compile(r"^(last|next|this) (week|month|year)$")
_MONTH_YEAR = re.compile(r"^(?:in |since |as of )?([a-z]{3,9})\.? (\d{4})$")
_YEAR = re.compile(r"^(?:in |since |as of )?(\d{4})$")
_NOW = {"today", "now", "right now", "currently", "at the moment", "these days"}


def _shift(moment: datetime, unit: str, amount: int) -> datetime:
    if unit == "day":
        return moment + timedelta(days=amount)
    if unit == "week":
        return moment + timedelta(weeks=amount)
    months = amount * (12 if unit == "year" else 1)
    index = moment.year * 12 + (moment.month - 1) + months
    year, month = divmod(index, 12)
    month += 1
    day = min(moment.day, calendar.monthrange(year, month)[1])
    return moment.replace(year=year, month=month, day=day)


def _count(token: str) -> int:
    return int(token) if token.isdigit() else _NUMBER_WORDS[token]


def resolve_time_expression(expr: str, turn_time: float) -> float | None:
    """Resolve a time phrase against the turn's time, or None if unsupported.

    The model returns the phrase verbatim; date arithmetic happens only here.
    Supported: today/now, yesterday, tomorrow, last/next/this week|month|year,
    "N units ago", "in N units", "in <month> <year>", "since <year>".
    """
    text = " ".join(expr.casefold().strip(" .,;!?").split())
    moment = datetime.fromtimestamp(turn_time, tz=UTC)
    if text in _NOW:
        return turn_time
    if text == "yesterday":
        return _shift(moment, "day", -1).timestamp()
    if text == "tomorrow":
        return _shift(moment, "day", 1).timestamp()
    if match := _LAST_NEXT.match(text):
        step = {"last": -1, "next": 1, "this": 0}[match.group(1)]
        return _shift(moment, match.group(2), step).timestamp()
    if match := _AGO.match(text):
        return _shift(moment, match.group(2), -_count(match.group(1))).timestamp()
    if match := _AHEAD.match(text):
        return _shift(moment, match.group(2), _count(match.group(1))).timestamp()
    if match := _MONTH_YEAR.match(text):
        month = _MONTHS.get(match.group(1))
        if month is not None:
            return datetime(int(match.group(2)), month, 1, tzinfo=UTC).timestamp()
    if match := _YEAR.match(text):
        year = int(match.group(1))
        if not 1900 <= year <= 2200:
            return None
        return datetime(year, 1, 1, tzinfo=UTC).timestamp()
    return None


def resolve_valid_from(
    kind: str, expr: str | None, turn_time: float
) -> tuple[float, bool]:
    """Return (valid_from, time_resolved). Falls back to the turn time."""
    if expr is not None and expr.strip():
        resolved = resolve_time_expression(expr, turn_time)
        return (turn_time, False) if resolved is None else (resolved, True)
    return turn_time, kind in ("stated_now", "unspecified")


# --- confidence, ids, provenance ------------------------------------------


def derive_confidence(*, hedged: bool, predicate_is_other: bool) -> float:
    """The stored confidence. Never the model's float (see module docstring)."""
    value = CONFIDENCE_HEDGED if hedged else CONFIDENCE_PLAIN
    if predicate_is_other:
        value = min(value, CONFIDENCE_OTHER)
    return value


def make_record_id(
    session_id: str, turn_id: str, subject: str, predicate: str, obj: str
) -> str:
    """Stable per scoped event, so replaying a turn cannot write it twice."""
    key = f"{session_id}|{turn_id}|{subject}|{predicate}|{obj.casefold()}"
    return "bel_" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:24]


def build_provenance(**fields: object) -> str:
    """`conversation|key=value|...`, values percent-encoded."""
    parts = ["conversation"]
    for key, value in fields.items():
        parts.append(f"{key}={quote(str(value), safe='')}")
    return "|".join(parts)


def parse_provenance(provenance: str) -> dict[str, str]:
    """Inverse of `build_provenance`; the leading source token is `source`."""
    head, *rest = provenance.split("|")
    parsed = {"source": head}
    for part in rest:
        key, _, value = part.partition("=")
        parsed[key] = unquote(value)
    return parsed


# --- parsing ---------------------------------------------------------------


def _excerpt(text: str) -> str:
    return " ".join(text.split())[:EXCERPT_CHARS]


def parse_extraction(raw: str, turn_text: str) -> Extracted | Failed:
    """Validate the model reply. Never raises; never guesses."""
    blocks = extract_json_blocks(raw)
    if not blocks:
        return Failed(FailureReason.NO_JSON, _excerpt(raw))
    try:
        data = json.loads(blocks[0])
    except ValueError:
        return Failed(FailureReason.NO_JSON, _excerpt(raw))
    if not isinstance(data, dict):
        return Failed(FailureReason.NOT_OBJECT, _excerpt(raw))
    items = data.get("beliefs")
    if not isinstance(items, list):
        return Failed(FailureReason.SCHEMA_VIOLATION, _excerpt(raw))

    records: list[ExtractedBelief] = []
    rejected: list[Rejection] = []
    for index, item in enumerate(items):
        if index >= MAX_RECORDS_PER_TURN:
            rejected.append(
                Rejection(FailureReason.SCHEMA_VIOLATION, "too many records")
            )
            break
        try:
            record = ExtractedBelief.model_validate(item)
        except ValidationError as error:
            rejected.append(
                Rejection(FailureReason.SCHEMA_VIOLATION, _excerpt(str(error)))
            )
            continue
        if record.evidence_span not in turn_text:
            rejected.append(
                Rejection(
                    FailureReason.SPAN_NOT_IN_TURN, _excerpt(record.evidence_span)
                )
            )
            continue
        if normalize_subject(record.subject) is None:
            rejected.append(
                Rejection(FailureReason.UNKNOWN_SUBJECT_FORM, _excerpt(record.subject))
            )
            continue
        records.append(record)
    return Extracted(records, rejected)


# --- the writer ------------------------------------------------------------


class BeliefWriter:
    """Turn the records an extractor names into store transitions."""

    def __init__(
        self,
        store: TemporalMemoryStore,
        extractor: BeliefExtractor | None = None,
        *,
        timeout_s: float = 30.0,
        predicates: dict[str, dict[str, str | None]] | None = None,
    ) -> None:
        self.store = store
        self.extractor = extractor
        self.timeout_s = timeout_s
        self.predicates = predicates if predicates is not None else load_predicates()
        # One writer at a time: the lookup of the active belief and the
        # transition that follows must not interleave with another turn's.
        self._lock = asyncio.Lock()
        self._warned_no_extractor = False

    async def write_turn(
        self,
        *,
        turn_text: str,
        turn_id: str,
        session_id: str,
        turn_time: float | None = None,
    ) -> WriteReport:
        report = WriteReport(turn_id=turn_id)
        when = time.time() if turn_time is None else turn_time
        if self.extractor is None:
            if not self._warned_no_extractor:
                self._warned_no_extractor = True
                _logger.warning(
                    "BELIEF_WRITER_ENABLED is on but no extractor is configured; "
                    "no belief will be written"
                )
            report.outcomes["no_extractor"] += 1
            return report

        parsed = await self._extract(turn_text)
        if isinstance(parsed, Failed):
            report.failed = parsed
            await self._log(
                turn_id, session_id, "failed", parsed.reason, parsed.excerpt
            )
            return report

        for rejection in parsed.rejected:
            report.rejected.append(rejection)
            await self._log(
                turn_id,
                session_id,
                "record_rejected",
                rejection.reason,
                rejection.detail,
            )
        if not parsed.records:
            report.outcomes["nothing_to_record"] += 1
            return report

        async with self._lock:
            for item in parsed.records:
                outcome = await self._write_one(item, turn_id, session_id, when)
                report.outcomes[outcome] += 1
                trace(
                    "belief_writer",
                    "record",
                    turn=turn_id,
                    predicate=item.predicate,
                    outcome=outcome,
                )
        return report

    async def _extract(self, turn_text: str) -> Extracted | Failed:
        assert self.extractor is not None
        try:
            raw = await asyncio.wait_for(
                self.extractor.extract(turn_text), timeout=self.timeout_s
            )
        except TimeoutError:
            return Failed(FailureReason.TIMEOUT)
        except ExtractionError as error:
            return Failed(error.reason, _excerpt(error.detail))
        except Exception as error:  # an extractor must not take the turn down
            return Failed(FailureReason.LLM_ERROR, _excerpt(repr(error)))
        if not isinstance(raw, str):
            return Failed(FailureReason.NO_JSON, _excerpt(repr(raw)))
        return parse_extraction(raw, turn_text)

    async def _log(
        self,
        turn_id: str,
        session_id: str,
        kind: str,
        reason: FailureReason,
        detail: str,
    ) -> None:
        _logger.warning(
            "belief extraction %s turn=%s reason=%s", kind, turn_id, reason.value
        )
        trace("belief_extractor", kind, turn=turn_id, reason=reason.value)
        try:
            await self.store.log_belief_extraction(
                turn_id=turn_id,
                session_id=session_id,
                kind=kind,
                reason=reason.value,
                detail=detail,
            )
        except MemoryStoreError:
            _logger.exception("could not record a belief extraction failure")

    def _cardinality(self, predicate: str) -> str:
        entry = self.predicates.get(predicate)
        return str(entry["cardinality"]) if entry else "other"

    async def _write_one(
        self, item: ExtractedBelief, turn_id: str, session_id: str, turn_time: float
    ) -> str:
        subject_pair = normalize_subject(item.subject)
        assert subject_pair is not None  # parse_extraction already checked
        subject, subject_kind = subject_pair
        predicate = item.predicate.strip().casefold().replace(" ", "_")
        known = predicate in self.predicates
        stored_predicate = predicate if known else "other"
        cardinality = self._cardinality(predicate)
        obj = " ".join(item.object.split())
        valid_from, resolved = resolve_valid_from(
            item.valid_time_kind, item.valid_from_expr, turn_time
        )
        record_id = make_record_id(session_id, turn_id, subject, stored_predicate, obj)
        extra = {} if known else {"raw_predicate": predicate}
        record = BeliefRecord(
            record_id=record_id,
            subject=subject,
            predicate=stored_predicate,
            object=obj,
            valid_from=valid_from,
            recorded_at=turn_time,
            confidence=derive_confidence(
                hedged=item.hedged, predicate_is_other=not known
            ),
            provenance=build_provenance(
                turn=turn_id,
                session=session_id,
                extractor=getattr(self.extractor, "name", "unset") + "@v1",
                span=hashlib.sha256(item.evidence_span.encode("utf-8")).hexdigest()[:8],
                time_resolved=str(resolved).lower(),
                model_conf="na" if item.confidence is None else item.confidence,
                subject_kind=subject_kind,
                kind=item.valid_time_kind,
                **extra,
            ),
        )

        if item.valid_time_kind == "past":
            return "skipped_past"
        try:
            if await self.store.get_belief(record_id) is not None:
                return "duplicate_skipped"
            if cardinality != "single":
                await self.store.store_belief(record)
                return "written"
            return await self._write_single(record, item.polarity == "correction")
        except DuplicateRecordError:
            return "duplicate_skipped"
        except InvalidIntervalError:
            return "skipped_out_of_order"
        except MemoryStoreError:
            _logger.exception("belief store rejected a write")
            return "store_error"

    async def _write_single(self, record: BeliefRecord, correction: bool) -> str:
        active = [
            belief
            for belief in await self.store.query_current_beliefs(record.subject)
            if belief.predicate == record.predicate
        ]
        if not active:
            await self.store.store_belief(record)
            return "written"
        existing = max(active, key=lambda b: (b.valid_from, b.recorded_at, b.record_id))
        if existing.object.casefold() == record.object.casefold():
            record = record.model_copy(update={"object": existing.object})
        decision_type = classify_contradiction(
            existing, record, explicit_correction=correction
        )
        if decision_type == "UPDATE" and record.valid_from < existing.valid_from:
            return "skipped_out_of_order"
        decision = ContradictionDecision(
            contradiction_type=decision_type,
            existing_record_id=existing.record_id,
            new_record_id=record.record_id,
            action_taken=decision_type.lower(),
            reason="belief writer",
        )
        await self.store.apply_contradiction(decision, record)
        return {
            "ELABORATION": "elaborated",
            "UPDATE": "updated",
            "CORRECTION": "corrected",
            "CONFLICT": "conflicted",
        }[decision_type]
