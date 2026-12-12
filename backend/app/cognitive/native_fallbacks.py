"""Pure-Python stand-ins for the `cognitive_rust` kernels (#302, #315).

The compiled extension is optional: an environment without the wheel
(a plain `pip install -r requirements.txt`, a CI job that skips maturin)
must still import every cognitive module and get the same numbers. Each
public function here tries the native kernel first and falls back to a
line-for-line Python port of it. The ports mirror the Rust arithmetic in
`crates/cognitive-rust/src/lib.rs` exactly, including its rounding and its
per-field defaults, and `tests/test_native_fallbacks.py` checks them against
the native build whenever it is installed.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

logger = logging.getLogger(__name__)

TrajectoryFrame = tuple[int, float, float, float]

_warned: set[str] = set()


def _native():
    try:
        import cognitive_rust
    except ImportError:
        return None
    return cognitive_rust


def _warn_once(kernel: str) -> None:
    if kernel in _warned:
        return
    _warned.add(kernel)
    logger.warning(
        "cognitive_rust extension not installed; using the pure-Python %s "
        "fallback. Build it with `maturin build --manifest-path "
        "crates/cognitive-rust/Cargo.toml --out target/wheels` for the native "
        "implementation.",
        kernel,
    )


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _round2(value: float) -> float:
    """Rust's `(x * 100.0).round() / 100.0`: half away from zero, not
    Python's round-half-to-even."""
    scaled = value * 100.0
    whole = math.floor(abs(scaled))
    if abs(scaled) - whole >= 0.5:
        whole += 1
    return math.copysign(whole, scaled) / 100.0


def py_generate_apra_trajectory(
    valence: float,
    arousal: float,
    dominance: float,
    fatigue: float,
    cortisol: float,
    dopamine: float,
    adrenaline: float,
) -> list[TrajectoryFrame]:
    """Port of `generate_apra_trajectory` (cognitive-rust lib.rs)."""
    trajectory: list[TrajectoryFrame] = []
    for step in range(60):
        t_ms = step * 50

        if t_ms < 200:
            breathing_dampening = -0.15 * (1.0 - (t_ms / 200.0))
        elif t_ms > 2700:
            breathing_dampening = -0.15 * ((t_ms - 2700.0) / 300.0)
        else:
            breathing_dampening = 0.0

        step_rate = _clamp(
            1.0
            + 0.20 * arousal
            - 0.10 * valence
            - 0.25 * fatigue
            + 0.10 * cortisol
            + 0.15 * adrenaline
            + breathing_dampening,
            0.60,
            1.80,
        )

        vibrato_amplitude = max(0.02 * (1.0 + 0.5 * dopamine - 0.6 * cortisol), 0.0)
        vibrato_ripple = vibrato_amplitude * math.sin(
            2.0 * math.pi * 6.0 * (t_ms / 1000.0)
        )
        step_pitch = _clamp(
            1.0
            + 0.05 * valence
            + 0.15 * arousal
            - 0.10 * dominance
            - 0.10 * fatigue
            + 0.08 * cortisol
            + 0.10 * dopamine
            + 0.20 * adrenaline
            + vibrato_ripple,
            0.50,
            2.00,
        )

        if t_ms < 150:
            vol_envelope = t_ms / 150.0
        elif t_ms > 2850:
            vol_envelope = (3000.0 - t_ms) / 150.0
        else:
            vol_envelope = 1.0

        step_volume = _clamp(
            (0.40 + 0.60 * dominance + 0.15 * dopamine + 0.20 * adrenaline)
            * vol_envelope,
            0.10,
            1.00,
        )

        trajectory.append(
            (t_ms, _round2(step_rate), _round2(step_pitch), _round2(step_volume))
        )
    return trajectory


def generate_apra_trajectory(
    valence: float,
    arousal: float,
    dominance: float,
    fatigue: float,
    cortisol: float,
    dopamine: float,
    adrenaline: float,
) -> list[TrajectoryFrame]:
    args = (valence, arousal, dominance, fatigue, cortisol, dopamine, adrenaline)
    native = _native()
    if native is None:
        _warn_once("APRA trajectory")
        return py_generate_apra_trajectory(*args)
    return [tuple(frame) for frame in native.generate_apra_trajectory(*args)]


# ─── ACT-R SQLite scoring ────────────────────────────────────


def _as_float(row: Mapping[str, Any], key: str, default: float) -> float:
    """PyO3 `extract::<f64>()` with `unwrap_or(default)`: ints and floats
    convert, None and anything else take the default."""
    value = row.get(key)
    if value is None or isinstance(value, (str, bytes)):
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _recall_count(row: Mapping[str, Any]) -> float:
    value = row.get("recall_count")
    if value is None or not isinstance(value, int):
        return 1.0
    return float(max(int(value), 1))


def _parse_embedding(value: Any) -> list[float]:
    if value is None:
        return []
    if isinstance(value, str):
        tokens = value.strip("[]").split(",")
        parsed: list[float] = []
        for token in tokens:
            token = token.strip()
            if not token:
                parsed.append(0.0)
                continue
            try:
                parsed.append(float(token))
            except ValueError:
                logger.warning(
                    "SQLite memory scoring: could not parse float token %r in an "
                    "embedding; skipping that row.",
                    token,
                )
                return []
        return parsed
    if isinstance(value, (list, tuple)):
        try:
            return [float(x) for x in value]
        except (TypeError, ValueError):
            return []
    return []


def _actr_spacing_bonus(
    recall_count: float, last_recall_ts: float, created_ts: float
) -> float:
    if recall_count < 2.0:
        return 0.0
    span_hours = (last_recall_ts - created_ts) / 3600.0
    if span_hours <= 0.0:
        return 0.0
    return 0.15 * math.log(span_hours / recall_count + 1.0)


def py_score_memories_actr_sqlite(
    query_vector: Sequence[float],
    rows: Sequence[Mapping[str, Any]],
    excluded: Iterable[str],
    current_valence: float,
    current_arousal: float,
    current_cortisol: float,
    decay_rate: float,
    spread_weight: float,
    threshold: float,
    now_ts: float,
) -> list[tuple[int, float, float]]:
    """Port of `score_memories_actr_sqlite` (cognitive-rust lib.rs)."""
    excluded = set(excluded)
    query = [float(x) for x in query_vector]
    mag1 = math.sqrt(sum(x * x for x in query))
    results: list[tuple[int, float, float]] = []
    for index, row in enumerate(rows):
        content = row.get("content")
        if not isinstance(content, str):
            content = ""
        if content in excluded:
            continue

        embedding = _parse_embedding(row.get("embedding"))
        if len(embedding) != len(query) or not query:
            continue

        dot = sum(x * y for x, y in zip(query, embedding, strict=True))
        mag2 = math.sqrt(sum(y * y for y in embedding))
        similarity = dot / (mag1 * mag2) if mag1 * mag2 > 0.0 else 0.0

        recall_count = _recall_count(row)
        last_recall_ts = _as_float(row, "_last_recall_ts", now_ts)
        created_ts = _as_float(row, "_created_ts", now_ts)
        valence = _as_float(row, "valence", 0.0)
        emotional_weight = _as_float(row, "emotional_weight", 0.0)
        importance_score = _as_float(row, "importance_score", 0.5)

        hours_since = max((now_ts - last_recall_ts) / 3600.0, 0.001)
        dv = valence - current_valence
        da = emotional_weight - current_arousal
        dist_emo = math.sqrt(dv * dv + da * da)
        spacing_bonus = _actr_spacing_bonus(recall_count, last_recall_ts, created_ts)

        base_activation = (
            math.log(recall_count)
            - decay_rate * math.log(hours_since + 1.0)
            + 1.5 * importance_score
            + 0.15 * (1.0 - dist_emo)
            + spacing_bonus
        )
        effective_similarity = similarity * (
            1.0
            + 0.1 * valence * emotional_weight
            - 0.2 * current_arousal * current_cortisol
        )
        spread_activation = spread_weight * effective_similarity
        score = base_activation + spread_activation - 0.5 * dist_emo

        if score > (threshold - 2.5) or importance_score >= 0.7:
            results.append((index, score, similarity))
    return results


def score_memories_actr_sqlite(
    query_vector: Sequence[float],
    rows: Sequence[Mapping[str, Any]],
    excluded: Iterable[str],
    current_valence: float,
    current_arousal: float,
    current_cortisol: float,
    decay_rate: float,
    spread_weight: float,
    threshold: float,
    now_ts: float,
) -> list[tuple[int, float, float]]:
    args = (
        query_vector,
        rows,
        excluded,
        current_valence,
        current_arousal,
        current_cortisol,
        decay_rate,
        spread_weight,
        threshold,
        now_ts,
    )
    native = _native()
    if native is None:
        _warn_once("ACT-R SQLite scoring")
        return py_score_memories_actr_sqlite(*args)
    return [tuple(item) for item in native.score_memories_actr_sqlite(*args)]
