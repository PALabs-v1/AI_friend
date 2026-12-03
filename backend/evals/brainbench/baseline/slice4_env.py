"""What every slice 4 run has in common: the design, the pinned settings
(D-077) and the offline stand-in embedder (D-078).

Nothing here calls a model.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import random
import re
from pathlib import Path

from app.config import AppSettings, Config
from evals.lifesim.personas import PANEL

# The approved design (prereg/slice-04.md, slice-04-seeds.md, D-048, D-054).
MODEL = "claude-opus-5-5"
# The model each provider serves. Claude is the approved baseline; Codex is the
# D-086 trial. One data set uses one of them throughout.
PROVIDER_MODELS = {"claude": MODEL, "codex": "gpt-6-luna"}
# Not settings of the app, but a CLI would bill an API account if it saw them.
KEY_VARIABLES = frozenset({"OPENAI_API_KEY", "OPENAI_BASE_URL", "CODEX_API_KEY"})
DEFAULT_SEEDS = (1000, 1001, 1002, 1003, 1004)
DESIGN_TURNS = 60
DESIGN_REPEATS = 5
SHUFFLE_BASE = 20261030

SLICE_FLAGS = (
    "AFFECT_USER_INPUT_ENABLED",
    "MOOD_STYLE_DRIVE_ENABLED",
    "TRUST_EVIDENCE_MODEL_ENABLED",
    "PERSONA_VALUE_SCREEN_ENABLED",
    "APPRAISAL_USER_FEELING_ENABLED",
)
_WINNER = {"AFFECT_USER_INPUT_ENABLED": True}
# Which slice flags each arm turns on. Every other slice flag must be off.
ARM_FLAGS: dict[str, dict[str, bool]] = {
    "current": {},
    "shuffled": {},
    "winner": _WINNER,
    "winner_shuffled": _WINNER,
}
SHUFFLED_ARMS = frozenset({"shuffled", "winner_shuffled"})

EMBEDDER_ID = "slice4-stand-in-hashed-words-v1"


def seed_archetype(seed: int) -> str:
    if seed not in DEFAULT_SEEDS:
        raise ValueError(f"seed {seed} is not in the registered seed list")
    return PANEL[DEFAULT_SEEDS.index(seed)]


def shuffled_indices(seed: int, n: int) -> list[int]:
    idx = list(range(n))
    random.Random(SHUFFLE_BASE + seed).shuffle(idx)
    return idx


def stand_in_embedding(text: str, dimension: int) -> list[float]:
    """A deterministic unit vector from hashed words (D-078).

    Texts that share words point in similar directions, so retrieval still
    ranks by overlap. It is not a semantic embedder, and results do not carry
    over to one.
    """
    vector = [0.0] * dimension
    for word in re.findall(r"\w+", text.lower()):
        digest = hashlib.sha256(word.encode()).digest()
        index = int.from_bytes(digest[:4], "big") % dimension
        vector[index] += 1.0 if digest[4] % 2 else -1.0
    norm = math.sqrt(sum(v * v for v in vector))
    if norm == 0.0:
        vector[0], norm = 1.0, 1.0
    return [v / norm for v in vector]


def setting_names() -> frozenset[str]:
    """Every environment variable name the settings object would read."""
    names: set[str] = set()
    for name, field in AppSettings.model_fields.items():
        names.add(name)
        if field.alias:
            names.add(field.alias)
        choices = getattr(field.validation_alias, "choices", None)
        if choices:
            names.update(c for c in choices if isinstance(c, str))
        elif isinstance(field.validation_alias, str):
            names.add(field.validation_alias)
    return frozenset(n.upper() for n in names)


def pinned_env(
    arm: str, empty_env_file: Path, base: dict[str, str] | None = None
) -> dict[str, str]:
    """The environment for one run: code defaults plus this arm's flags.

    Every variable the settings object would read is removed, and the `.env`
    lookup is pointed at an empty file. Other variables stay, because the
    local CLI needs them to start and sign in.
    """
    source = dict(os.environ if base is None else base)
    names = setting_names() | KEY_VARIABLES
    env = {k: v for k, v in source.items() if k.upper() not in names}
    env["AI_FRIEND_ENV_PATH"] = str(empty_env_file)
    for flag, value in ARM_FLAGS[arm].items():
        env[flag] = "true" if value else "false"
    return env


def pin_problems(arm: str) -> list[str]:
    """Why this process is not running on pinned settings. Empty means it is."""
    problems: list[str] = []
    path = os.environ.get("AI_FRIEND_ENV_PATH", "")
    if not path or not Path(path).is_file() or Path(path).stat().st_size:
        problems.append("AI_FRIEND_ENV_PATH must name an existing empty file")
    elif list(Config._llm_env_files) != [Path(path)]:
        problems.append("settings were loaded from a different env file")
    names = setting_names()
    leaked = sorted(
        k for k in os.environ if k.upper() in names and k not in ARM_FLAGS[arm]
    )
    if leaked:
        problems.append(f"settings overridden by the environment: {leaked}")
    for flag in SLICE_FLAGS:
        want = ARM_FLAGS[arm].get(flag, False)
        if getattr(Config, flag) is not want:
            problems.append(f"{flag} must be {want} for arm {arm!r}")
    return problems


def settings_fingerprint() -> str:
    """A hash of every setting except the slice flags and the CLI path.

    Runs are only pooled when this matches. Values are hashed, never stored.
    """
    skip = set(SLICE_FLAGS) | {"CLAUDE_CODE_EXECUTABLE"}
    values = {
        name: repr(getattr(Config, name))
        for name in sorted(AppSettings.model_fields)
        if name not in skip
    }
    return hashlib.sha256(json.dumps(values).encode()).hexdigest()[:16]


def atomic_write_json(path: Path, value: object) -> None:
    """Write JSON so that a killed process never leaves half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    with tmp.open("w") as handle:
        json.dump(value, handle, indent=2)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)
