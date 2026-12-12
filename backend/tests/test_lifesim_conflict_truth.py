"""#311: contradiction probes look turns up by id and compare a misstatement
against the value that was true when it was said, not the earliest mention."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from types import SimpleNamespace

from evals.lifesim import probes
from evals.lifesim.generate import build
from evals.lifesim.schema import Claim

T0 = datetime(2026, 1, 1)


def _turn(tid: str, day: int):
    return SimpleNamespace(turn_id=tid, t=T0 + timedelta(days=day))


def _mention(day, value, aid, truthful=True):
    claim = Claim("job", "title", value, truthful, assertion_id=aid)
    return (_turn(f"u{day:07d}", day), SimpleNamespace(), claim)


def _sim(**values):
    return SimpleNamespace(
        timeline=SimpleNamespace(get=lambda aid: SimpleNamespace(value=values[aid]))
    )


def test_a_superseded_earlier_value_is_not_the_truth():
    # Day 1: "barista" (a1). Day 10: promoted, "manager" (a2) supersedes it.
    # Day 20: misstatement "chef" about a2. The earliest mention is stale.
    claims = {
        ("job", "title", "a1"): [_mention(1, "barista", "a1")],
        ("job", "title", "a2"): [_mention(10, "manager", "a2")],
    }
    wrong = Claim("job", "title", "chef", False, assertion_id="a2")
    turn, _, claim = probes._truth_as_of(
        _sim(a1="barista", a2="manager"),
        claims,
        wrong,
        T0 + timedelta(days=20),
        T0 + timedelta(days=30),
    )
    assert claim.value == "manager"
    assert turn.turn_id == "u0000010"


def test_truth_told_only_after_the_misstatement_still_counts():
    claims = {("job", "title", "a2"): [_mention(25, "manager", "a2")]}
    wrong = Claim("job", "title", "chef", False, assertion_id="a2")
    _, _, claim = probes._truth_as_of(
        _sim(a2="manager"),
        claims,
        wrong,
        T0 + timedelta(days=20),
        T0 + timedelta(days=30),
    )
    assert claim.value == "manager"


def test_no_conflict_when_the_true_value_was_never_told():
    claims = {("job", "title", "a1"): [_mention(1, "barista", "a1")]}
    wrong = Claim("job", "title", "chef", False, assertion_id="a2")
    assert (
        probes._truth_as_of(
            _sim(a1="barista", a2="manager"),
            claims,
            wrong,
            T0 + timedelta(days=20),
            T0 + timedelta(days=30),
        )
        is None
    )


def test_without_an_assertion_id_the_value_current_when_said_wins():
    claims = {
        ("job", "title", None): [
            _mention(1, "barista", None),
            _mention(10, "manager", None),
        ]
    }
    wrong = Claim("job", "title", "chef", False)
    _, _, claim = probes._truth_as_of(
        _sim(), claims, wrong, T0 + timedelta(days=20), T0 + timedelta(days=30)
    )
    assert claim.value == "manager"


def test_contradiction_probes_do_not_depend_on_contiguous_turn_ids():
    sim, turns, annotations, _probes, answers = build(1001, "chatty_student", "1y")
    original = [
        (a.answer, a.support_turn_ids)
        for a in answers
        if a.category == "contradiction_surface"
    ]
    assert original, "seed 1001 is expected to produce a contradiction probe"

    # Same conversation, ids spaced out (u0000003, u0000006, ...). The old
    # code read turns[int(id[1:]) - 1] and so looked at the wrong turn.
    def sparse(tid):
        return f"u{int(tid[1:]) * 3:07d}" if tid else tid

    turns2 = [replace(t, turn_id=sparse(t.turn_id)) for t in turns]
    annotations2 = [
        replace(a, turn_id=sparse(a.turn_id), corrects_turn=sparse(a.corrects_turn))
        for a in annotations
    ]
    _p, answers2 = probes.build(sim, turns2, annotations2)
    renumbered = [
        (a.answer, a.support_turn_ids)
        for a in answers2
        if a.category == "contradiction_surface"
    ]
    assert renumbered == [
        (values, [sparse(tid) for tid in ids]) for values, ids in original
    ]
