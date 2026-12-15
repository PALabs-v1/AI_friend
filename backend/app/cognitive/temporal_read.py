"""Slice 8, step 1: read what is currently true from the temporal belief store.

Retrieved memory snippets carry no link to beliefs, so a stale snippet ("I live
in Bergen") can still surface after the belief store says Oslo. This module
does not filter snippets. It builds a short, deterministic block of facts the
user has stated, resolved at an explicit time, and the prompt tells the model
that block wins on present-tense facts. History is only ever shown, never
removed: a historical question gets the rows that held then, or the timeline.

What it does:

* `classify_temporal_intent` reads the message for a past-tense question and,
  where the phrase has a time, resolves it in code (same resolver as the
  writer). Everything else is a present-tense question.
* `read_facts` queries the store with an explicit time. A present question uses
  `now`, not the store's default current query, which ignores validity time and
  would show a future-dated update before its date. Disputed slots are shown as
  unresolved, never as one value. A store that cannot be read yields an
  explicit "unavailable" view, never a guess.
* `mark_stale` prefixes a retrieved snippet that names a value the user has
  since replaced (and names no current value for that slot). It labels, it does
  not drop, so a false positive costs a caveat and no history is hidden.

Design choice and limits: `docs/brain-v4/results/slice-08/README.md`.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal

from ..state.memory_records import BeliefRecord
from ..state.temporal_store import TemporalMemoryStore
from .belief_writer import resolve_time_expression

_logger = logging.getLogger(__name__)

MAX_FACT_LINES = 20
MIN_STALE_VALUE_CHARS = 3
STALE_PREFIX = "[possibly outdated, the user has since said otherwise] "

HEADING_PRESENT = (
    "WHAT THE USER HAS TOLD YOU THAT IS CURRENT (authoritative for present-tense "
    "questions; if a recalled memory below disagrees about a present fact, this "
    "list wins)"
)
HEADING_PAST = (
    "WHAT THE USER HAS TOLD YOU ABOUT THE PAST (older facts, not necessarily current)"
)
HEADING_UNAVAILABLE = (
    "CURRENT FACTS UNAVAILABLE (your record of what is currently true about the "
    "user could not be read; do not state present-tense personal facts as "
    "certain, say you are unsure)"
)

_NUMBER = (
    r"(?:\d{1,3}|a|an|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)"
)
_UNIT = r"(?:day|week|month|year)s?"
# (pattern, group holding a phrase the time resolver understands, or None)
_HISTORICAL = (
    (re.compile(rf"\b({_NUMBER} {_UNIT} ago)\b"), 1),
    (re.compile(r"\b(last (?:week|month|year))\b"), 1),
    (re.compile(r"\b(in (?:19|20)\d{2})\b"), 1),
    (re.compile(r"\bback in ((?:19|20)\d{2})\b"), 1),
    (re.compile(r"\b(?:used to|did (?:i|we|you) use to)\b"), None),
    (re.compile(r"\bback in\b"), None),
    (re.compile(r"\bbefore (?:i|we|you)\b"), None),
    (re.compile(r"\b(?:previously|formerly)\b"), None),
    (re.compile(r"\bwhen i was\b"), None),
    (re.compile(r"\bat (?:that|the) time\b"), None),
)
_WORD = re.compile(r"[^\W\d_]+", re.UNICODE)


@dataclass(frozen=True)
class TemporalIntent:
    kind: Literal["present", "historical"]
    as_of: float | None = None
    phrase: str | None = None


def classify_temporal_intent(message: str, now: float) -> TemporalIntent:
    """Present unless the message asks about the past; resolve a dated phrase."""
    text = " ".join(message.casefold().split())
    for pattern, group in _HISTORICAL:
        match = pattern.search(text)
        if not match:
            continue
        if group is None:
            return TemporalIntent("historical", None, match.group(0))
        phrase = match.group(group)
        return TemporalIntent(
            "historical", resolve_time_expression(phrase, now), phrase
        )
    return TemporalIntent("present")


@dataclass
class FactsView:
    heading: str
    lines: list[str] = field(default_factory=list)
    unavailable: bool = False
    # (subject, predicate) -> values the user has replaced / values now current
    replaced: dict[tuple[str, str], set[str]] = field(default_factory=dict)
    current: dict[tuple[str, str], set[str]] = field(default_factory=dict)


def _date(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp, tz=UTC).strftime("%Y-%m-%d")


def subject_label(subject: str) -> str:
    if subject == "user":
        return "the user"
    if subject.startswith("user."):
        return "the user's " + subject.removeprefix("user.").replace("_", " ")
    if subject.startswith("person:"):
        return subject.removeprefix("person:").title()
    return subject


def _predicate_label(predicate: str) -> str:
    return predicate.replace("_", " ")


def _shown(belief: BeliefRecord, message_words: set[str]) -> bool:
    """`other` rows have no readable predicate, so they are not rendered."""
    return belief.predicate != "other" and _relevant(belief.subject, message_words)


def _relevant(subject: str, message_words: set[str]) -> bool:
    """The user always; anyone else only if the message names them."""
    if subject == "user":
        return True
    name = subject.removeprefix("user.").removeprefix("person:")
    parts = {part for part in _WORD.findall(name.replace("_", " "))}
    return bool(parts) and parts <= message_words


def _slot(belief: BeliefRecord) -> tuple[str, str]:
    return (belief.subject, belief.predicate)


def _current_line(belief: BeliefRecord) -> str:
    doubt = " (said with some doubt)" if belief.confidence < 0.8 else ""
    return (
        f"{subject_label(belief.subject)} {_predicate_label(belief.predicate)}: "
        f"{belief.object} (since {_date(belief.valid_from)}){doubt}"
    )


def _span_line(belief: BeliefRecord) -> str:
    end = "now" if belief.valid_until is None else _date(belief.valid_until)
    note = " (a mistake the user corrected)" if belief.status == "INVALIDATED" else ""
    return (
        f"{subject_label(belief.subject)} {_predicate_label(belief.predicate)}: "
        f"{belief.object} ({_date(belief.valid_from)} to {end}){note}"
    )


def _unresolved_lines(rows: list[BeliefRecord]) -> list[str]:
    groups: dict[tuple[str, str], list[str]] = {}
    for belief in rows:
        if belief.status == "DISPUTED":
            groups.setdefault(_slot(belief), []).append(belief.object)
    return [
        f"{subject_label(subject)} {_predicate_label(predicate)}: unresolved, "
        f"the user has said {' and '.join(sorted(set(values)))}"
        for (subject, predicate), values in groups.items()
    ]


async def read_facts(
    store: TemporalMemoryStore, message: str, now: float
) -> FactsView | None:
    """Return the facts block for `message`, or None when there is nothing to say."""
    intent = classify_temporal_intent(message, now)
    words = {word.casefold() for word in _WORD.findall(message)}
    try:
        everything = await store.query_historical_beliefs()
        rows = [b for b in everything if _shown(b, words)]
        if intent.kind == "present":
            return _present_view(
                await store.query_current_beliefs(as_of=now), rows, words
            )
        if intent.as_of is not None:
            held = await store.query_current_beliefs(as_of=intent.as_of)
            return _dated_view(held, words, intent.as_of)
        return _timeline_view(rows)
    except Exception:  # the resolver is down: say so, never guess
        _logger.exception("temporal facts could not be read")
        return FactsView(HEADING_UNAVAILABLE, unavailable=True)


def _present_view(
    held: list[BeliefRecord], rows: list[BeliefRecord], words: set[str]
) -> FactsView | None:
    current = [b for b in held if _shown(b, words)]
    lines = [_current_line(b) for b in current] + _unresolved_lines(rows)
    if not lines:
        return None
    view = FactsView(HEADING_PRESENT, lines[:MAX_FACT_LINES])
    for belief in current:
        view.current.setdefault(_slot(belief), set()).add(belief.object.casefold())
    held_ids = {belief.record_id for belief in held}
    for belief in rows:
        if belief.status in ("SUPERSEDED", "INVALIDATED") and (
            belief.record_id not in held_ids
        ):
            slot = _slot(belief)
            if belief.object.casefold() not in view.current.get(slot, set()):
                view.replaced.setdefault(slot, set()).add(belief.object.casefold())
    return view


def _dated_view(held: list[BeliefRecord], words: set[str], as_of: float) -> FactsView:
    lines = [_span_line(b) for b in held if _shown(b, words)]
    if not lines:
        lines = [f"nothing the user told you covers {_date(as_of)}"]
    return FactsView(f"{HEADING_PAST}, as of {_date(as_of)}", lines[:MAX_FACT_LINES])


def _timeline_view(rows: list[BeliefRecord]) -> FactsView:
    shown = [b for b in rows if b.status in ("ACTIVE", "SUPERSEDED", "INVALIDATED")]
    shown.sort(key=lambda b: (b.subject, b.predicate, b.valid_from, b.recorded_at))
    lines = [_span_line(b) for b in shown] or ["nothing the user told you covers this"]
    return FactsView(HEADING_PAST, lines[:MAX_FACT_LINES])


def mark_stale(content: str, view: FactsView) -> str:
    """Label a snippet that names a replaced value and no current one."""
    for slot, old_values in view.replaced.items():
        current = view.current.get(slot, set())
        lowered = content.casefold()
        if any(_names(lowered, value) for value in current):
            continue
        if any(
            len(old) >= MIN_STALE_VALUE_CHARS and _names(lowered, old)
            for old in old_values
        ):
            return STALE_PREFIX + content
    return content


def _names(text: str, value: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(value)}(?!\w)", text) is not None
