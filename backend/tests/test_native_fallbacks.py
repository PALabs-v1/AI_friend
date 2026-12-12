"""Pure-Python fallbacks for the cognitive_rust kernels (#302, #315).

Two properties: every module that uses a kernel still imports and works
when the compiled wheel is absent, and the Python ports give the native
kernels' numbers whenever the wheel is installed to compare against.
"""

import importlib
import math
import random
import sys

import pytest

from app.cognitive import native_fallbacks as nf

try:
    import cognitive_rust
except ImportError:  # pragma: no cover - depends on the environment
    cognitive_rust = None

needs_native = pytest.mark.skipif(
    cognitive_rust is None, reason="cognitive_rust wheel not built"
)


@pytest.fixture
def no_native(monkeypatch):
    """Make `import cognitive_rust` raise ImportError, as in an environment
    that never built the wheel."""
    monkeypatch.setitem(sys.modules, "cognitive_rust", None)


def _states(count=40, seed=7):
    rng = random.Random(seed)
    yield (0.0, 0.5, 0.5, 0.0, 0.0, 0.0, 0.0)
    yield (-1.0, 1.0, 0.0, 1.0, 1.0, 0.0, 1.0)
    yield (1.0, 0.0, 1.0, 0.0, 0.0, 1.0, 0.0)
    for _ in range(count):
        yield (
            rng.uniform(-1, 1),
            rng.uniform(0, 1),
            rng.uniform(0, 1),
            rng.uniform(0, 1),
            rng.uniform(0, 1),
            rng.uniform(0, 1),
            rng.uniform(0, 1),
        )


def test_round2_matches_rust_half_away_from_zero():
    # Python's round() is half-to-even: round(0.125, 2) == 0.12.
    assert nf._round2(0.125) == 0.13
    assert nf._round2(2.5 / 100.0) == 0.03
    assert nf._round2(-0.125) == -0.13


@needs_native
@pytest.mark.parametrize("state", list(_states()))
def test_python_trajectory_matches_native(state):
    native = cognitive_rust.generate_apra_trajectory(*state)
    ported = nf.py_generate_apra_trajectory(*state)
    assert len(ported) == len(native) == 60
    for (t1, r1, p1, v1), (t2, r2, p2, v2) in zip(ported, native, strict=True):
        assert t1 == t2
        assert (r1, p1, v1) == pytest.approx((r2, p2, v2), abs=1e-9)


def test_trajectory_falls_back_without_the_wheel(no_native):
    frames = nf.generate_apra_trajectory(0.0, 0.5, 0.5, 0.0, 0.0, 0.0, 0.0)
    assert frames == nf.py_generate_apra_trajectory(0.0, 0.5, 0.5, 0.0, 0.0, 0.0, 0.0)
    assert frames[0][0] == 0 and frames[-1][0] == 2950


@pytest.mark.parametrize(
    "module",
    ["app.cognitive.expression", "app.agents.surfacing_agent"],
)
def test_modules_import_without_the_wheel(no_native, monkeypatch, module):
    # Import fresh copies under the blocked extension, then put the
    # originals back so other tests keep the module objects they hold.
    saved = {
        name: mod
        for name, mod in sys.modules.items()
        if name == module or name.startswith(module + ".")
    }
    for name in saved:
        monkeypatch.delitem(sys.modules, name)
    imported = importlib.import_module(module)
    assert imported is not None


def test_derive_expression_works_without_the_wheel(no_native):
    from app.cognitive.expression import derive_speech_expression

    expression = derive_speech_expression({"valence": 0.2, "arousal": 0.6})
    assert len(expression.trajectory) == 60


def _row(rng, dim, **overrides):
    row = {
        "content": f"memory {rng.random()}",
        "embedding": [rng.uniform(-1, 1) for _ in range(dim)],
        "recall_count": rng.randint(0, 9),
        "_last_recall_ts": 1_700_000_000.0 - rng.uniform(0, 3_000_000),
        "_created_ts": 1_690_000_000.0 - rng.uniform(0, 3_000_000),
        "valence": rng.uniform(-1, 1),
        "emotional_weight": rng.uniform(0, 1),
        "importance_score": rng.uniform(0, 1),
    }
    row.update(overrides)
    return row


def _sqlite_rows(dim=8, seed=3):
    rng = random.Random(seed)
    rows = [_row(rng, dim) for _ in range(30)]
    rows.append(_row(rng, dim, embedding="[" + ", ".join(["0.25"] * dim) + "]"))
    rows.append(_row(rng, dim, embedding="[0.1, bogus, 0.3]"))
    rows.append(_row(rng, dim, embedding=None))
    rows.append(_row(rng, dim, embedding=[0.1] * (dim - 1)))
    rows.append(_row(rng, dim, recall_count=None, valence=None, importance_score=None))
    rows.append(_row(rng, dim, recall_count=2.5, _created_ts=None))
    rows.append(_row(rng, dim, content="skip me"))
    rows.append({"embedding": [0.0] * dim})
    return rows


SCORE_ARGS = {
    "excluded": {"skip me"},
    "current_valence": 0.1,
    "current_arousal": 0.6,
    "current_cortisol": 0.3,
    "decay_rate": 0.5,
    "spread_weight": 1.2,
    "threshold": 0.4,
    "now_ts": 1_700_000_000.0,
}


def _call(fn, query, rows):
    a = SCORE_ARGS
    return fn(
        query,
        rows,
        a["excluded"],
        a["current_valence"],
        a["current_arousal"],
        a["current_cortisol"],
        a["decay_rate"],
        a["spread_weight"],
        a["threshold"],
        a["now_ts"],
    )


@needs_native
def test_python_sqlite_scoring_matches_native():
    rng = random.Random(11)
    query = [rng.uniform(-1, 1) for _ in range(8)]
    rows = _sqlite_rows()
    native = _call(cognitive_rust.score_memories_actr_sqlite, query, rows)
    ported = _call(nf.py_score_memories_actr_sqlite, query, rows)
    assert [i for i, _, _ in ported] == [i for i, _, _ in native]
    for (_, s1, c1), (_, s2, c2) in zip(ported, native, strict=True):
        assert s1 == pytest.approx(s2, rel=1e-12, abs=1e-12)
        assert c1 == pytest.approx(c2, rel=1e-12, abs=1e-12)


def test_sqlite_scoring_falls_back_without_the_wheel(no_native):
    rng = random.Random(11)
    query = [rng.uniform(-1, 1) for _ in range(8)]
    rows = _sqlite_rows()
    results = _call(nf.score_memories_actr_sqlite, query, rows)
    assert results == _call(nf.py_score_memories_actr_sqlite, query, rows)
    indices = {i for i, _, _ in results}
    skipped = {i for i, row in enumerate(rows) if row.get("content") == "skip me"}
    assert not indices & skipped
    assert all(math.isfinite(score) for _, score, _ in results)
