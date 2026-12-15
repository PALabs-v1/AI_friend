"""Gate tests for the slice 7 gold loader, counter and no-model replay."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from app.cognitive.belief_writer import load_predicates
from evals import belief_gold as gold
from evals.lifesim.world import ATTRIBUTES


def _write(path: Path, rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


def _claim(entity, attribute, value, assertion_id, truthful=True):
    return {
        "entity": entity,
        "attribute": attribute,
        "value": value,
        "truthful": truthful,
        "about": None,
        "assertion_id": assertion_id,
        "hedged": False,
    }


def _assertion(assertion_id, entity, attribute, value, start, end, supersedes=None):
    return {
        "assertion_id": assertion_id,
        "entity": entity,
        "attribute": attribute,
        "value": value,
        "valid_from": start,
        "valid_to": end,
        "supersedes": supersedes,
    }


@pytest.fixture
def run(tmp_path) -> gold.Run:
    """Six turns: a move, a restatement, a move back-and-forth, a correction, noise."""
    root = tmp_path / "run"
    (root / "oracle").mkdir(parents=True)
    (root / "manifest.json").write_text(json.dumps({"seed": 1, "archetype": "x"}))
    (root / "oracle" / "world.json").write_text(
        json.dumps(
            {
                "user_name": "Jessie",
                "people": {
                    "person:p001": {
                        "entity": "person:p001",
                        "name": "Lena",
                        "relation": "mother",
                    },
                    "person:p002": {
                        "entity": "person:p002",
                        "name": "Sam",
                        "relation": "partner",
                    },
                },
            }
        )
    )
    turns = [
        ("u1", "s1", "2026-01-01T10:00:00", "I live in Bergen."),
        ("u2", "s1", "2026-02-01T10:00:00", "I moved from Bergen to Oslo."),
        (
            "u3",
            "s2",
            "2026-03-01T10:00:00",
            "Lena works at Acme and Sam is her partner.",
        ),
        ("u4", "s2", "2026-03-02T10:00:00", "I like salsa. No, I meant swimming."),
        ("u5", "s3", "2026-04-01T10:00:00", "The weather is nice."),
        ("u6", "s3", "2026-05-01T10:00:00", "I'm planning a trip."),
    ]
    _write(
        root / "public" / "turns.jsonl",
        [
            {"turn_id": i, "session_id": s, "t": t, "text": x, "speaker": "user"}
            for i, s, t, x in turns
        ],
    )
    annotations = [
        {"turn_id": "u1", "claims": [_claim("user", "home_city", "Bergen", "a1")]},
        {
            "turn_id": "u2",
            "claims": [
                _claim("user", "home_city", "Bergen", "a1"),
                _claim("user", "home_city", "Oslo", "a2"),
            ],
        },
        {
            "turn_id": "u3",
            "claims": [
                _claim("person:p001", "employer", "Acme", "a3"),
                _claim("person:p001", "partner", "person:p002", "a4"),
                _claim("person:p001", "status", "alive", "a5"),
                _claim("plan:x", "when", "soon", "a6"),
            ],
        },
        {
            "turn_id": "u4",
            "corrects_turn": "u4",
            "claims": [_claim("user", "hobby", "swimming", "a7")],
        },
        {"turn_id": "u5", "claims": []},
        {"turn_id": "u6", "claims": [_claim("plan:y", "what", "trip", "a8")]},
    ]
    _write(
        root / "oracle" / "annotations.jsonl",
        [{"intent": "x", "tags": [], **a} for a in annotations],
    )
    _write(
        root / "oracle" / "timeline.jsonl",
        [
            _assertion(
                "a1",
                "user",
                "home_city",
                "Bergen",
                "2020-01-01T00:00:00",
                "2026-02-01T10:00:00",
            ),
            _assertion(
                "a2", "user", "home_city", "Oslo", "2026-02-01T10:00:00", None, "a1"
            ),
            _assertion(
                "a3", "person:p001", "employer", "Acme", "2020-01-01T00:00:00", None
            ),
            _assertion(
                "a4",
                "person:p001",
                "partner",
                "person:p002",
                "2020-01-01T00:00:00",
                None,
            ),
            _assertion(
                "a5", "person:p001", "status", "alive", "2020-01-01T00:00:00", None
            ),
            _assertion("a7", "user", "hobby", "swimming", "2026-03-02T10:00:00", None),
        ],
    )
    return gold.load_run(root)


def test_only_covered_slot_claims_are_gold(run):
    assert [(c.entity, c.predicate, c.value) for c in run.gold] == [
        ("user", "lives_in", "Bergen"),
        ("user", "lives_in", "Bergen"),
        ("user", "lives_in", "Oslo"),
        ("person:p001", "works_at", "Acme"),
        ("person:p001", "partner_is", "Sam"),  # the partner id resolves to a name
        ("user", "hobby", "swimming"),
    ]
    lena = next(c for c in run.gold if c.predicate == "works_at")
    assert (
        lena.subjects == {"person:lena", "user.mother"} and lena.subject_text == "Lena"
    )


def test_counts_separate_what_the_predicates_cover_from_what_they_do_not(run):
    counts = gold.count_run(run)
    assert counts["turns"] == 6 and counts["claim_turns"] == 4
    assert counts["slot_claim_records"] == 6
    assert counts["unique_slot_assertions"] == 5  # a1 a2 a3 a4 a7
    assert counts["supersession_pairs"] == 1  # a2 supersedes a1
    assert counts["correction_turns"] == 1
    assert counts["unmapped_slot_records"] == 1  # person status
    assert counts["unmapped_slot_assertions"] == 1
    assert counts["user_self_claims"] == 4


def test_panel_counts_add_up(run):
    assert gold.count_panel([run, run])["slot_claim_records"] == 12


def test_a_claim_about_an_ended_value_is_marked_ended_unless_it_is_a_correction(run):
    by_value = {(c.turn_id, c.value): c for c in run.gold}
    assert by_value[("u1", "Bergen")].ended is False  # not yet replaced at u1
    assert by_value[("u2", "Bergen")].ended is True  # "from Bergen", already replaced
    assert by_value[("u2", "Oslo")].ended is False
    assert (
        by_value[("u4", "swimming")].corrects and not by_value[("u4", "swimming")].ended
    )


def test_the_oracle_names_every_gold_claim_of_the_aimed_turn(run):
    oracle = gold.OracleExtractor(run)
    oracle.aim("u3")
    reply = json.loads(
        asyncio.run(oracle.extract("Lena works at Acme and Sam is her partner."))
    )
    assert [(b["subject"], b["predicate"], b["object"]) for b in reply["beliefs"]] == [
        ("Lena", "works_at", "Acme"),
        ("Lena", "partner_is", "Sam"),
    ]
    oracle.aim("u2")
    kinds = {
        b["object"]: b["valid_time_kind"]
        for b in json.loads(asyncio.run(oracle.extract("x")))["beliefs"]
    }
    assert kinds == {"Bergen": "past", "Oslo": "stated_now"}
    with pytest.raises(AssertionError):
        gold.OracleExtractor(run).extract  # noqa: B018 - nothing aimed yet
        asyncio.run(gold.OracleExtractor(run).extract("x"))


def test_the_replay_ends_on_the_gold_value_and_never_loses_a_row(run):
    result = asyncio.run(gold.replay_gold(run))

    assert result.history_violations == 0
    assert (result.update_slots, result.update_slots_correct) == (1, 1)
    assert result.misses == []
    assert result.outcomes["skipped_past"] == 1  # "from Bergen"
    assert result.outcomes["updated"] == 1  # Bergen to Oslo
    # hobby is multi-valued, so its correction is appended, not applied
    assert result.outcomes["corrected"] == 0


def test_a_slot_whose_final_value_was_never_told_is_excluded_and_counted(run, tmp_path):
    rows = [
        json.loads(line)
        for line in (run.path / "oracle" / "timeline.jsonl").read_text().splitlines()
    ]
    rows.append(
        _assertion("a9", "user", "home_city", "Pune", "2026-03-15T00:00:00", None, "a2")
    )
    _write(run.path / "oracle" / "timeline.jsonl", rows)
    result = asyncio.run(gold.replay_gold(gold.load_run(run.path)))

    assert result.unstated_final == 1 and result.update_slots == 0


def test_a_wrong_store_outcome_is_reported_as_a_miss(run, monkeypatch):
    """A writer that fails to supersede must show up as a miss, not a pass."""
    from app.cognitive import belief_writer

    async def never_update(self, record, correction):
        await self.store.store_belief(record)
        return "written"

    monkeypatch.setattr(belief_writer.BeliefWriter, "_write_single", never_update)
    result = asyncio.run(gold.replay_gold(run))

    assert result.update_slots_correct == 0
    assert result.misses and result.misses[0]["want"] == "oslo"
    assert "bergen" in result.misses[0]["got"]  # stale value left current


def test_a_generated_panel_replays_with_no_history_loss(tmp_path):
    from evals.lifesim.generate import generate

    generate(2000, "socialite", "3m", tmp_path / "g")
    result = asyncio.run(gold.replay_gold(gold.load_run(tmp_path / "g")))

    assert result.history_violations == 0
    assert result.update_slots_correct == result.update_slots


def test_every_gold_attribute_has_a_predicate_and_the_maps_agree():
    predicates = load_predicates()
    assert set(gold.user_predicates()) == set(ATTRIBUTES)
    assert set(gold.PERSON_PREDICATE.values()) <= set(predicates)
    assert set(gold.user_predicates().values()) <= set(predicates)
