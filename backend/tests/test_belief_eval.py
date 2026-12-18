"""Gate tests for the slice 7 eval harness. Fake extractors only: no model runs."""

from __future__ import annotations

import asyncio
import json

import pytest

from app.cognitive.belief_writer import (
    ExtractedBelief,
    ExtractionError,
    FailureReason,
)
from evals import belief_eval as ev
from evals import belief_gold as gold
from evals.lifesim.generate import generate


def run_async(coro):
    return asyncio.run(coro)


@pytest.fixture(scope="module")
def panel(tmp_path_factory):
    root = tmp_path_factory.mktemp("panel")
    runs = []
    for seed, archetype in ((2000, "socialite"), (2001, "steady_professional")):
        generate(seed, archetype, "3m", root / f"{seed}")
        runs.append(gold.load_run(root / f"{seed}"))
    return runs


def record(**over) -> ExtractedBelief:
    base = {
        "subject": "I",
        "predicate": "lives_in",
        "object": "Oslo",
        "evidence_span": "x",
        "valid_time_kind": "stated_now",
    }
    base.update(over)
    return ExtractedBelief.model_validate(base)


def claim(**over) -> gold.GoldClaim:
    base = {
        "turn_id": "u1",
        "session_id": "s1",
        "t": 0.0,
        "entity": "user",
        "attribute": "home_city",
        "predicate": "lives_in",
        "value": "Oslo",
        "subjects": frozenset({"user"}),
        "subject_text": "I",
        "truthful": True,
        "hedged": False,
        "assertion_id": "a1",
        "corrects": False,
        "ended": False,
    }
    base.update(over)
    return gold.GoldClaim(**base)


# --- frozen matching rules -------------------------------------------------


@pytest.mark.parametrize(
    ("a", "b", "expected"),
    [
        ("Oslo", "oslo", True),
        ("the Oslo", "Oslo", True),
        ("Oslo, Norway", "Oslo", True),
        ("Os", "Oslo", False),
        ("New York", "York", True),
        ("Sam's Cafe", "sams cafe", False),
        ("", "Oslo", False),
        ("Oslo", "", False),
    ],
)
def test_value_matching_rules(a, b, expected):
    assert ev.values_match(a, b) is expected


def test_a_record_matches_on_subject_predicate_and_value():
    assert ev.record_matches(record(), claim())
    assert ev.record_matches(record(subject="me", predicate="Lives In"), claim())
    assert not ev.record_matches(record(subject="Lena"), claim())
    assert not ev.record_matches(record(predicate="works_at"), claim())
    assert not ev.record_matches(record(object="Bergen"), claim())


def test_a_third_person_matches_by_name_or_relation():
    gold_claim = claim(
        entity="person:p1",
        predicate="works_at",
        value="Acme",
        subjects=frozenset({"person:lena", "user.mother"}),
    )
    assert ev.record_matches(
        record(subject="Lena", predicate="works_at", object="Acme"), gold_claim
    )
    assert ev.record_matches(
        record(subject="my mother", predicate="works_at", object="Acme"), gold_claim
    )
    assert not ev.record_matches(
        record(subject="Sam", predicate="works_at", object="Acme"), gold_claim
    )


# --- sampling --------------------------------------------------------------


def test_sampling_takes_every_claim_turn_and_two_noise_turns_each(panel):
    run = panel[0]
    sample = ev.sample_run(run, seed=1)
    claim_turns = {c.turn_id for c in run.gold}

    assert set(sample.claim_ids) == claim_turns
    assert len(sample.noise_ids) == 2 * len(claim_turns)
    assert not set(sample.noise_ids) & claim_turns
    unmapped = {t for t, _ in gold.unmapped_slot_assertions(run)}
    assert not set(sample.noise_ids) & unmapped
    pool = len(sample.noise_ids) * sample.noise_weight
    assert pool == pytest.approx(
        len([t for t in run.turns if t["turn_id"] not in claim_turns | unmapped])
    )


def test_sampling_is_seeded_and_the_seed_matters(panel):
    a = ev.sample_run(panel[0], seed=1)
    assert ev.sample_run(panel[0], seed=1).noise_ids == a.noise_ids
    assert ev.sample_run(panel[0], seed=2).noise_ids != a.noise_ids


def test_turn_ids_come_back_in_stream_order(panel):
    sample = ev.sample_run(panel[0])
    order = [t["turn_id"] for t in panel[0].turns]
    assert sample.turn_ids == sorted(sample.turn_ids, key=order.index)


def test_the_projection_counts_calls_and_the_ceiling(panel):
    samples = [ev.sample_run(r) for r in panel]
    plan = ev.project_calls(samples)

    assert plan["calls_variant_a"] == plan["claim_turns"] + plan["noise_turns"]
    assert plan["calls_variant_b_max"] == 2 * plan["calls_variant_a"]
    assert plan["ceiling"] == 14_400


# --- controls: oracle, noisy, shuffled -------------------------------------


def oracle_for(run):
    return gold.OracleExtractor(run)


def test_the_oracle_scores_perfectly_and_clears_every_floor(panel):
    result = run_async(ev.evaluate(panel, oracle_for))
    summary = result["summary"]

    assert summary["recall"]["value"] == 1.0
    assert summary["failure_rate"]["value"] == 0.0
    assert summary["label_matched_share"] == 1.0
    assert summary["history_violations"] == 0
    assert summary["update_value"]["value"] == 1.0
    assert result["calls_made"] == result["sample"]["calls_variant_a"]
    floors = result["floors"]
    assert all(v for k, v in floors.items() if k != "supported_precision_lower")
    assert floors["supported_precision_lower"] is None  # waits for the audit


def test_the_shuffled_control_collapses(panel):
    result = run_async(ev.evaluate(panel, oracle_for))
    assert result["shuffled_recall"] <= ev.FLOORS["shuffled_recall_max"]
    assert result["shuffled_recall"] < result["summary"]["recall"]["value"] - 0.4


def test_a_noisy_extractor_lowers_recall_and_current_value(panel):
    result = run_async(
        ev.evaluate(
            panel,
            lambda run: ev.NoisyExtractor(gold.OracleExtractor(run), drop=0.5, seed=3),
        )
    )
    summary = result["summary"]
    assert summary["recall"]["value"] < 0.8
    assert summary["update_value"]["value"] < 1.0
    assert summary["history_violations"] == 0  # a bad extractor never loses a row


def test_failed_calls_recall_nothing_and_stay_in_the_denominator(panel):
    result = run_async(
        ev.evaluate(
            panel,
            lambda run: ev.NoisyExtractor(
                gold.OracleExtractor(run), drop=0, wrong_value=0, fail=1.0
            ),
        )
    )
    summary = result["summary"]
    assert summary["recall"]["value"] == 0.0
    assert summary["failure_rate"]["value"] == 1.0
    assert summary["failures_by_reason"] == {
        "timeout": result["sample"]["claim_turns"] + result["sample"]["noise_turns"]
    }
    assert result["floors"]["failure_rate"] is False


def test_an_extractor_that_raises_something_odd_is_a_failed_turn_not_a_crash(panel):
    class Broken:
        name = "broken"

        async def extract(self, turn_text):
            raise RuntimeError("boom")

    result = run_async(ev.evaluate(panel[:1], lambda run: Broken()))
    assert result["summary"]["failures_by_reason"] == {
        "llm_error": result["sample"]["claim_turns"] + result["sample"]["noise_turns"]
    }


def test_garbage_replies_count_as_failures_with_their_parse_reason(panel):
    class Chatty:
        name = "chatty"

        async def extract(self, turn_text):
            return "I would be happy to help with that."

    result = run_async(ev.evaluate(panel[:1], lambda run: Chatty()))
    assert set(result["summary"]["failures_by_reason"]) == {"no_json"}
    assert result["summary"]["recall"]["value"] == 0.0


def test_the_call_budget_stops_the_run(panel):
    with pytest.raises(ev.BudgetExceededError):
        run_async(ev.evaluate(panel, oracle_for, max_calls=5))


# --- precision: unmatched records and the audit ----------------------------


def over_emitting(run):
    """The oracle plus one invented record on every turn."""

    class Extra(gold.OracleExtractor):
        async def extract(self, turn_text):
            data = json.loads(await super().extract(turn_text))
            data["beliefs"].append(
                {
                    "subject": "user",
                    "predicate": "likes",
                    "object": "pasta",
                    "evidence_span": turn_text,
                    "valid_time_kind": "stated_now",
                }
            )
            return json.dumps(data)

    return Extra(run)


def test_unmatched_records_go_to_the_audit_and_lower_the_label_share(panel):
    result = run_async(ev.evaluate(panel, over_emitting, with_shuffled=False))
    summary = result["summary"]

    assert summary["label_matched_share"] < 1.0
    assert summary["unmatched_claim_records"] > 0
    assert summary["unmatched_noise_records_weighted"] > 0


def test_the_audit_sample_is_seeded_capped_and_hides_the_stratum(panel):
    result = run_async(ev.evaluate(panel, over_emitting, with_shuffled=False))
    rows = ev.audit_sample(result["scores"], size=40, seed=7)

    assert len(rows) == 40
    assert rows == ev.audit_sample(result["scores"], size=40, seed=7)
    assert rows != ev.audit_sample(result["scores"], size=40, seed=8)
    view = ev.rater_view(rows)
    assert set(view[0]) == {"key", "turn_text", "claimed", "supported"}
    everything = ev.audit_sample(result["scores"], size=10**6)
    assert len(everything) == sum(len(s.unmatched) for s in result["scores"])


def test_precision_estimate_combines_labels_with_the_audited_share(panel):
    result = run_async(ev.evaluate(panel, over_emitting, with_shuffled=False))
    scores = result["scores"]
    rows = ev.audit_sample(scores, size=10**6)

    everything_supported = {r["key"]: True for r in rows}
    assert ev.precision_estimate(scores, everything_supported, rows)["value"] == (
        pytest.approx(1.0)
    )
    nothing_supported = {r["key"]: False for r in rows}
    low = ev.precision_estimate(scores, nothing_supported, rows)["value"]
    assert low == pytest.approx(result["summary"]["label_matched_share"], abs=1e-9)
    assert 0 < low < 1


def test_precision_is_not_reported_when_a_stratum_has_no_audited_rows(panel):
    result = run_async(ev.evaluate(panel, over_emitting, with_shuffled=False))
    rows = ev.audit_sample(result["scores"], size=10**6)
    only_claim = [r for r in rows if r["stratum"] == "claim"]
    estimate = ev.precision_estimate(
        result["scores"], {r["key"]: True for r in only_claim}, only_claim
    )
    assert estimate["value"] is None and "stratum" in estimate["note"]


def test_no_unmatched_records_is_reported_not_passed(panel):
    result = run_async(ev.evaluate(panel, oracle_for, with_shuffled=False))
    estimate = ev.precision_estimate(result["scores"], {}, [])
    assert estimate["value"] is None and "not a pass" in estimate["note"]


# --- bootstrap -------------------------------------------------------------


def test_cluster_bootstrap_is_seeded_and_brackets_the_point():
    pairs = [(8, 10), (6, 10), (9, 10), (5, 10), (7, 10)]
    a = ev.cluster_bootstrap(pairs, seed=1)
    assert a == ev.cluster_bootstrap(pairs, seed=1)
    assert a["lower"] <= a["value"] <= a["upper"]
    assert a["value"] == pytest.approx(35 / 50)


def test_cluster_bootstrap_resamples_whole_personas():
    """One persona at 0 and one at 1 can give 0, 0.5 or 1, never a pooled in-between."""
    out = ev.cluster_bootstrap([(0, 10), (10, 10)], seed=0)
    assert out["lower"] == 0.0 and out["upper"] == 1.0


def test_cluster_bootstrap_with_no_denominator_says_none():
    assert ev.cluster_bootstrap([(0, 0)])["value"] is None
    assert ev.cluster_bootstrap([])["value"] is None


# --- the CachedExtractor ---------------------------------------------------


def test_cached_extractor_replays_text_and_failures():
    cached = ev.CachedExtractor(
        {
            "a": ev.Prediction("a", raw='{"beliefs": []}'),
            "b": ev.Prediction("b", failure="timeout"),
        }
    )
    cached.aim("a")
    assert run_async(cached.extract("x")) == '{"beliefs": []}'
    cached.aim("b")
    with pytest.raises(ExtractionError) as caught:
        run_async(cached.extract("x"))
    assert caught.value.reason is FailureReason.TIMEOUT


# --- the run record --------------------------------------------------------


def test_the_run_record_is_json_safe_and_carries_no_turn_text(panel):
    result = run_async(ev.evaluate(panel, oracle_for))
    text = json.dumps(ev.record_of(result, arm="oracle"))

    assert json.loads(text)["arm"] == "oracle"
    for turn in panel[0].turns[:50]:
        assert turn["text"] not in text


def test_the_only_command_that_reaches_a_model_needs_an_approval():
    with pytest.raises(SystemExit):
        ev.main(["run"])
    assert ev.main(["timing", "--model", "m", "--ollama-url", "http://x"]) == 2


# --- timing run ------------------------------------------------------------


def test_the_timing_run_times_the_calls_and_keeps_the_raw_replies(panel):
    class Slow:
        name = "slow"

        async def extract(self, turn_text):
            await asyncio.sleep(0.01)
            return json.dumps({"beliefs": []})

    lines: list[str] = []
    out = run_async(ev.run_timing(panel, Slow(), turns=6, log=lines.append))

    assert out["calls"] == 6 and len(lines) == 6
    assert (
        out["seconds"]["mean"] > 0 and out["seconds"]["max"] >= out["seconds"]["median"]
    )
    assert out["rows"][0]["raw"] == '{"beliefs": []}'
    assert out["projected_hours"]["tune_variant_b_max"] == pytest.approx(
        2 * out["projected_hours"]["tune_variant_a"], rel=0.05
    )
    assert not out["failures"]


def test_the_timing_run_picks_the_same_turns_for_the_same_seed(panel):
    class Echo:
        name = "echo"

        async def extract(self, turn_text):
            return "no json"

    first = run_async(ev.run_timing(panel, Echo(), turns=8, seed=4))
    again = run_async(ev.run_timing(panel, Echo(), turns=8, seed=4))
    other = run_async(ev.run_timing(panel, Echo(), turns=8, seed=5))

    ids = lambda r: [(x["run_seed"], x["turn_id"]) for x in r["rows"]]
    assert ids(first) == ids(again) != ids(other)
    assert first["failures"] == {"no_json": 8}


def test_the_timing_command_refuses_without_an_approval_and_over_twenty_calls(capsys):
    assert ev.main(["timing"]) == 2
    assert (
        ev.main(
            [
                "timing",
                "--approved-by",
                "D-1",
                "--ollama-url",
                "http://x",
                "--model",
                "m",
                "--turns",
                "21",
            ]
        )
        == 2
    )
    assert "refused" in capsys.readouterr().err


def test_predicates_outside_the_frozen_list_are_counted_apart_from_precision(panel):
    def inventive(run):
        class Extra(gold.OracleExtractor):
            async def extract(self, turn_text):
                data = json.loads(await super().extract(turn_text))
                for predicate in ("future", "other", "Lives In"):
                    data["beliefs"].append(
                        {
                            "subject": "user",
                            "predicate": predicate,
                            "object": "nowhere",
                            "evidence_span": turn_text,
                            "valid_time_kind": "stated_now",
                        }
                    )
                return json.dumps(data)

        return Extra(run)

    result = run_async(ev.evaluate(panel[:1], inventive, with_shuffled=False))
    turns = result["sample"]["claim_turns"] + result["sample"]["noise_turns"]
    rows = ev.audit_sample(result["scores"], size=10**6)

    assert result["summary"]["out_of_vocabulary_records"] == 2 * turns
    assert {r["predicate"] for r in rows} == {"Lives In"}  # spelled oddly, still in


def test_the_projection_leaves_out_the_model_load_on_the_first_call(panel):
    class Loads:
        name = "loads"
        first = True

        async def extract(self, turn_text):
            delay, self.first = (0.4 if self.first else 0.001), False
            await asyncio.sleep(delay)
            return json.dumps({"beliefs": []})

    out = run_async(ev.run_timing(panel, Loads(), turns=5))

    assert out["first_call_seconds"] >= 0.4
    assert out["seconds"]["mean"] < 0.1


# --- subsample and the score command ---------------------------------------


def test_a_subsample_keeps_both_strata_and_restates_the_noise_weight(panel):
    full = ev.sample_run(panel[0])
    half = ev.subsample(full, 0.5, seed=3)

    assert set(half.claim_ids) <= set(full.claim_ids)
    assert set(half.noise_ids) <= set(full.noise_ids)
    assert len(half.claim_ids) == round(len(full.claim_ids) * 0.5)
    assert half.claim_ids == ev.subsample(full, 0.5, seed=3).claim_ids

    # weighted non-claim turns per claim turn is what it was before
    def ratio(sample):
        return sample.noise_weight * len(sample.noise_ids) / len(sample.claim_ids)

    assert ratio(half) == pytest.approx(ratio(full))
    with pytest.raises(ValueError):
        ev.subsample(full, 0, seed=1)


def test_sampled_scoring_scores_only_the_asked_turns(panel):
    record = run_async(ev.score_sampled(panel, oracle_for, turns=60))

    assert 55 <= record["calls_made"] <= 65
    assert len(record["predictions"]) == record["calls_made"]
    assert record["summary"]["recall"]["value"] == 1.0
    assert record["summary"]["label_matched_share"] == 1.0
    # store-level results mean nothing on a subsample
    assert record["summary"]["history_violations"] is None
    assert record["floors"]["history_preserved"] is None
    assert record["floors"]["update_value_lower"] is None
    assert len(record["prompt_sha"]) == 16
    json.dumps(record)


def test_the_score_command_is_refused_without_approval_or_over_the_cap(capsys):
    assert ev.main(["score", "--turns", "10"]) == 2
    base = ["score", "--approved-by", "D-1", "--ollama-url", "http://x", "--model", "m"]
    assert ev.main([*base, "--turns", "601"]) == 2
    assert "refused" in capsys.readouterr().err


def test_the_offset_picks_seeds_outside_the_tournament_panel(tmp_path):
    runs = gold._generate_panel("tune", "1w", 2, tmp_path, offset=100)
    assert [r.seed for r in runs] == [2100, 2101]
