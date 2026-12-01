"""The rule that decides whether another model may stand in for Opus (D-086)."""

from __future__ import annotations

import json

import pytest

from evals.brainbench.baseline import slice4_compare as compare
from evals.brainbench.baseline import slice4_env as design
from evals.brainbench.baseline.slice4_summary import run_path

OTHER = "gpt-6-luna"


def _changes(values: list[float]) -> dict[str, float]:
    return {f"turn{i}": v for i, v in enumerate(values)}


def test_a_small_change_in_either_direction_counts_as_no_change():
    assert [compare.direction(v) for v in (0.011, 0.01, 0.0, -0.01, -0.011)] == [
        1,
        0,
        0,
        0,
        -1,
    ]


@pytest.mark.parametrize(
    ("offset", "verdict"), [(0.02, "pass"), (0.03, "pass"), (0.032, "fail")]
)
def test_the_gap_may_be_at_most_one_and_a_half_times_opus_against_itself(
    offset, verdict
):
    one = _changes([0.5] * 20)
    two = _changes([0.52] * 20)  # Opus differs from itself by 0.02
    # Below both Opus runs by `offset` from their midpoint: its mean gap to the
    # two of them is `offset` once it lies outside the pair.
    candidate = _changes([0.51 - offset] * 20)
    result = compare.judge(one, two, candidate)
    assert result["limits"]["gap_at_most"] == pytest.approx(0.03)
    assert result["candidate_against_opus"]["gap"] == pytest.approx(offset)
    assert result["verdict"] == verdict


@pytest.mark.parametrize(("flipped", "verdict"), [(1, "pass"), (2, "fail")])
def test_agreement_may_be_five_points_below_opus_against_itself(flipped, verdict):
    # The two Opus runs always agree on direction but differ a lot in size, so
    # the gap limit is wide and only the agreement limit can fail.
    one = _changes([0.5] * 20)
    two = _changes([2.0] * 20)
    candidate = _changes([0.5] * (20 - flipped) + [-0.5] * flipped)
    result = compare.judge(one, two, candidate)
    assert result["opus_against_opus"]["agreement"] == 1.0
    assert result["limits"]["agreement_at_least"] == pytest.approx(0.95)
    assert result["candidate_against_opus"]["agreement"] == pytest.approx(
        1 - flipped / 20
    )
    assert result["gap_ok"]
    assert result["verdict"] == verdict


def test_if_opus_repeats_itself_exactly_only_an_exact_match_passes():
    one = _changes([0.2, -0.2, 0.0])
    assert compare.judge(one, one, dict(one))["verdict"] == "pass"
    near = one | {"turn0": 0.2001}
    assert compare.judge(one, one, near)["verdict"] == "fail"


def _write(raw, model, *, status="ok", turns=compare.TURNS, shift=0.0):
    for seed in compare.SEEDS:
        outcomes = [
            {"turn_id": f"u{i}", "valence_delta": 0.1 + shift} for i in range(turns)
        ]
        design.atomic_write_json(
            run_path(raw, compare.ARM, seed, 0),
            {"status": status, "model_requested": model, "outcomes": outcomes},
        )


def _main(tmp_path):
    return compare.main(
        [
            "--opus1",
            str(tmp_path / "o1"),
            "--opus2",
            str(tmp_path / "o2"),
            "--candidate",
            str(tmp_path / "c"),
            "--candidate-model",
            OTHER,
        ]
    )


def test_it_reads_the_three_data_folders(tmp_path, capsys):
    _write(tmp_path / "o1", design.MODEL)
    _write(tmp_path / "o2", design.MODEL, shift=0.02)
    _write(tmp_path / "c", OTHER, shift=0.01)
    assert _main(tmp_path) == 0
    result = json.loads(capsys.readouterr().out)
    assert (result["turns"], result["verdict"]) == (74, "pass")


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"model": design.MODEL}, "expected gpt-6-luna"),
        ({"model": OTHER, "status": "invalid"}, "must be ok"),
        ({"model": OTHER, "turns": 36}, "36 turns"),
    ],
)
def test_it_refuses_runs_the_rule_does_not_describe(tmp_path, capsys, change, message):
    _write(tmp_path / "o1", design.MODEL)
    _write(tmp_path / "o2", design.MODEL)
    _write(tmp_path / "c", **change)
    assert _main(tmp_path) == 1
    assert message in capsys.readouterr().err
