"""Gate tests for the model-free slice 4 test. Hand-written text; no model.

None of these tests runs the word list on a dev-seed message.
"""

import asyncio
from datetime import datetime, timedelta
from unittest.mock import patch

import pytest

from app.config import Config
from evals.brainbench.baseline import slice4_nomodel as run

TEXTS = (
    ("I am so happy and glad, this is wonderful!", 0.8),
    ("I hate this, it is terrible and awful.", -0.8),
    ("The meeting is at three on Thursday.", 0.0),
    ("Thank you, I love it.", 0.6),
    ("I am sad and everything is horrible.", -0.6),
)


def _slots():
    start = datetime(2026, 1, 1, 9)
    return [
        (f"t{i}", text, label, start + timedelta(hours=7 * i))
        for i, (text, label) in enumerate(TEXTS)
    ]


@pytest.fixture(scope="module")
def replays():
    order = range(len(TEXTS))
    return {on: asyncio.run(run.replay(_slots(), on, order)) for on in (False, True)}


def test_flag_off_never_moves_mood(replays):
    assert [r["mood_delta"] for r in replays[False]] == [0.0] * len(TEXTS)
    assert run.check_gate("off", replays[False]) == 0
    assert run.separation(replays[False]) == 0.0


def test_flag_on_moves_mood_by_the_stated_formula(replays):
    rows = replays[True]
    run.check_gate("on", rows)
    first = rows[0]
    assert first["congruence"] > 0
    assert first["mood_delta"] == pytest.approx(0.24 * first["congruence"])
    assert rows[1]["congruence"] < 0 and rows[1]["mood_delta"] < 0


def test_the_replay_restores_the_settings(replays):
    assert Config.AFFECT_USER_INPUT_ENABLED is False
    assert Config.SYSTEM2_APPRAISAL_ENABLED is True


@pytest.mark.parametrize(
    "arm, change",
    [
        ("off", {"mood_delta": 1e-12}),
        ("on", {"mood_delta": 0.5}),
        ("on", {"congruence": 0.123}),
        ("on", {"relationship_impact": 0.9}),
    ],
)
def test_the_gate_refuses_a_replay_that_is_not_the_formula(replays, arm, change):
    rows = [dict(r) for r in replays[arm == "on"]]
    rows[0] |= change
    with pytest.raises(run.GateFailed):
        run.check_gate(arm, rows)


def test_shuffled_order_moves_texts_and_keeps_labels():
    order = [1, 0, 2, 3, 4]
    rows = asyncio.run(run.replay(_slots(), False, order))
    assert [r["text"] for r in rows] == [TEXTS[i][0] for i in order]
    assert [r["label"] for r in rows] == [label for _, label in TEXTS]


def _row(label, score, delta=None):
    return {
        "label": label,
        "congruence": score,
        "mood_delta": 0.24 * score if delta is None else delta,
        "text": "x",
    }


def _arms(on_rows, shuffled_rows, seeds=12):
    return {
        "on": {s: [dict(r) for r in on_rows] for s in range(seeds)},
        "on_shuffled": {s: [dict(r) for r in shuffled_rows] for s in range(seeds)},
    }


GOOD = [_row(0.8, 0.5), _row(-0.8, -0.5), _row(0.0, 0.0)]
BLIND = [_row(0.8, 0.0), _row(-0.8, 0.0), _row(0.0, 0.0)]


def test_a_word_list_that_reads_the_labels_passes_all_three_rules():
    result = run.measure(_arms(GOOD, BLIND), draws=200)
    assert result["verdict"] == "pass"
    assert [r["value"] for r in result["rules"].values()] == [1.0, 1.0, 1.0]


@pytest.mark.parametrize(
    "on, shuffled, failing",
    [
        (BLIND, BLIND, {"direction", "words", "bad_news"}),
        (GOOD, GOOD, {"words"}),
        # Mood separates, but negative messages are read as often up as down.
        (
            [_row(0.8, 0.5, 0.2), _row(-0.8, 0.5, -0.2), _row(-0.8, -0.5, -0.2)],
            BLIND,
            {"bad_news"},
        ),
    ],
)
def test_each_rule_can_fail_by_itself(on, shuffled, failing):
    result = run.measure(_arms(on, shuffled), draws=200)
    assert result["verdict"] == "fail"
    assert {n for n, r in result["rules"].items() if not r["passes"]} == failing


def test_a_small_separation_fails_even_when_it_is_certain():
    # 1 of 10 positive turns is read: Cliff's delta is 0.1, under 0.147.
    on = [_row(0.8, 0.5)] + [_row(0.8, 0.0)] * 9 + [_row(-0.8, -0.5, 0.0)] * 10
    result = run.measure(_arms(on, BLIND), draws=200)
    direction = result["rules"]["direction"]
    assert direction["value"] == pytest.approx(0.1)
    assert direction["low"] > 0 and not direction["passes"]


def test_intervals_repeat_exactly():
    arms = _arms(GOOD, BLIND)
    arms["on"][0] = [_row(0.8, -0.5), _row(-0.8, 0.5)]
    assert run.measure(arms, draws=200) == run.measure(arms, draws=200)


def test_every_dev_seed_builds_with_the_registered_labels():
    labels = [label for seed in run.SEEDS for _, _, label, _ in run.conversation(seed)]
    assert len(run.SEEDS) == 95 and len(labels) == 95 * run.TURNS
    assert sum(v > run.LABEL_CUT for v in labels) == 772
    assert sum(v < -run.LABEL_CUT for v in labels) == 161


def test_named_feeling_turns_leave_both_arms():
    named = _row(0.8, 0.5) | {"turn_id": "a", "text": "I’m glad; we won."}
    other = _row(-0.8, -0.5) | {"turn_id": "b"}
    moved = _row(0.8, 0.5) | {"turn_id": "b", "text": "I’m glad; we won."}
    arms = {
        "on": {0: [named, other]},
        "on_shuffled": {0: [other | {"turn_id": "a"}, moved]},
    }
    kept = run.without_named_feelings(arms)
    assert [r["turn_id"] for r in kept["on"][0]] == ["b"]
    assert [r["turn_id"] for r in kept["on_shuffled"][0]] == ["b"]


def test_a_summary_covers_every_reported_item():
    off = [_row(0.8, 0.0), _row(-0.8, 0.0)]
    arms = _arms(GOOD, BLIND, seeds=3)
    arms["off"] = {s: [dict(r) for r in off] for s in range(3)}
    for rows in (r for seeds in arms.values() for r in seeds.values()):
        for i, row in enumerate(rows):
            row |= {
                "turn_id": f"t{i}",
                "mood_before": 0.0,
                "relationship_impact": 0.0,
                "benevolence_delta": 0.01,
                "competence_delta": -0.01,
            }
    with patch.object(run, "check_gate", return_value=0):
        result = run.summarize(arms, draws=50)
    assert set(result) == {
        "verdict",
        "rules",
        "flag_off_separation",
        "turns_with_halved_impact",
        "coverage",
        "plain_messages",
        "trust",
        "without_named_feelings",
        "named_feeling_turns",
    }
    assert result["flag_off_separation"] == 0.0
    assert {
        g: sum(v[k] for k in ("below", "zero", "above"))
        for g, v in result["plain_messages"].items()
    } == dict.fromkeys(("bad_news", "good_news", "hostile", "neutral"), 10)


def test_coverage_counts_each_label():
    rows = [_row(0.8, 0.5), _row(0.8, 0.0), _row(-0.8, 0.2), _row(0.05, -0.1)]
    assert run.coverage(rows) == {
        "positive": {"turns": 2, "below": 0, "zero": 1, "above": 1},
        "negative": {"turns": 1, "below": 0, "zero": 0, "above": 1},
        "neutral": {"turns": 1, "below": 1, "zero": 0, "above": 0},
    }


def test_the_run_refuses_unpinned_settings(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("AI_FRIEND_ENV_PATH", raising=False)
    out = tmp_path / "run"
    assert run.main(["--out", str(out)]) == 2
    assert "empty file" in capsys.readouterr().err
    assert not out.exists()
