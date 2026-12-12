"""CLAUDE.md must not name files that do not exist.

Three times in three days a stale path in a document caused a real problem: the
Persona Guard's `paths:` filter pointed at `backend/persona/**`, so the guard
never ran when the identity seeds changed (#88); `backend/README.md` told
readers to launch Python voice/STT modules that are now Rust binaries (#88); and
CLAUDE.md described cortisol as an open item months after it shipped, which sent
a reader off to build something that already existed (#90).

CLAUDE.md is the highest-leverage instance because it is loaded as instructions
and read in present tense, so a stale claim there is not history -- it is a
wrong answer, delivered with authority, to whoever reads it next.

Only the *mechanical* half is enforced here: a path named in backticks either
resolves or it does not. Prose staleness ("still", "not yet", "open item") is
deliberately **not** asserted -- that judgement needs a human, and a fuzzy check
that cries wolf gets muted, which is how the Persona Guard's markup step came to
be ignored for its whole life.
"""

import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
CLAUDE_MD = REPO_ROOT / "CLAUDE.md"

# A path named in CLAUDE.md is written relative to whichever directory the
# surrounding prose is talking about; these are the roots that prose uses.
CANDIDATE_ROOTS = (
    REPO_ROOT,
    REPO_ROOT / "backend",
    REPO_ROOT / "backend" / "app",
)

# Bare filenames ("brain_agent.py") are searched for by basename, but only
# inside live source -- `_archive/` holds retired twins of several live modules
# (voice/agent.py most notably), so searching it would let a doc reference
# "resolve" to the very file it was supposed to stop pointing at.
BASENAME_SEARCH_ROOTS = (
    REPO_ROOT / "backend" / "app",
    REPO_ROOT / "backend" / "crates",
    REPO_ROOT / "backend" / "scripts",
)

_PATHISH_SUFFIXES = (".py", ".md", ".json", ".toml", ".yml", ".yaml", ".rs", ".sql")


def _backticked(text: str) -> list[str]:
    return sorted(set(re.findall(r"`([^`\n]+)`", text)))


def _is_pathish(token: str) -> bool:
    if " " in token or token.startswith("$"):
        return False
    stripped = token.rstrip("*/")
    if not stripped:
        return False
    return "/" in token or stripped.endswith(_PATHISH_SUFFIXES)


def _resolves(token: str) -> bool:
    # `cognitive/**` and `app/` both denote a directory; compare on the stem.
    stem = token.rstrip("*").rstrip("/")
    if not stem:
        return False

    if "/" in stem:
        return any((root / stem).exists() for root in CANDIDATE_ROOTS)

    if any((root / stem).exists() for root in CANDIDATE_ROOTS):
        return True
    return any(any(root.rglob(stem)) for root in BASENAME_SEARCH_ROOTS if root.exists())


def test_claude_md_exists():
    """Everything below is vacuously true if the file moved."""
    assert CLAUDE_MD.is_file(), f"CLAUDE.md not found at {CLAUDE_MD}"


def test_every_path_named_in_claude_md_exists():
    """A path in CLAUDE.md that does not resolve is a wrong answer to whoever
    reads it next -- and, when the same string is also a CI `paths:` filter, a
    silently disabled workflow.

    Reports every broken reference at once: fixing stale docs one failure per
    run is how they stay stale.
    """
    tokens = [
        token
        for token in _backticked(CLAUDE_MD.read_text(encoding="utf-8"))
        if _is_pathish(token)
    ]

    # If the extractor stops matching anything, this test would pass while
    # checking nothing -- the always-green failure mode this repo has now hit
    # twice (the Persona Guard seed glob, and an empty eval `Check`).
    assert len(tokens) >= 20, (
        f"only {len(tokens)} path-shaped tokens found in CLAUDE.md; the "
        "extractor is probably broken rather than the document being short"
    )

    missing = [token for token in tokens if not _resolves(token)]
    assert not missing, "CLAUDE.md names paths that do not exist: " + ", ".join(
        repr(token) for token in missing
    )


@pytest.mark.parametrize(
    "token,expected",
    [
        ("backend/app/contracts.py", True),
        ("cognitive/**", True),  # glob -> directory stem
        ("app/", True),  # trailing slash
        ("brain_agent.py", True),  # bare filename, found by search
        ("voice/agent.py", False),  # archived; must NOT resolve
        ("prosody.py", False),  # archived twin; must NOT resolve
        ("state/no_such_module.py", False),
    ],
)
def test_the_resolver_distinguishes_live_paths_from_archived_ones(token, expected):
    """The resolver is the whole test; if it answered True for everything the
    check above would pass on any document.

    `voice/agent.py` and `prosody.py` are the load-bearing cases: both exist
    under `_archive/`, and both are exactly the kind of reference that has
    already shipped in docs. A basename search that reached into `_archive`
    would confirm the stale path instead of catching it.
    """
    assert _resolves(token) is expected


# ---------------------------------------------------------------------------
# .agents/CONTEXT.md Architecture Snapshot (#305)
#
# CLAUDE.md names CONTEXT.md as the tie-breaker when architecture docs
# disagree, so its present-tense snapshot gets the same mechanical check, plus
# one more: a crate bullet that names a dependency in backticks must match the
# crate's Cargo.toml. The snapshot once claimed `voice-agent` ran ONNX through
# `ort`, a crate it has never depended on. Only the snapshot is checked; the
# dated entries after it are a ledger and are not rewritten.
# ---------------------------------------------------------------------------

try:  # Python 3.11+
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - older interpreters
    tomllib = None

CONTEXT_MD = REPO_ROOT / ".agents" / "CONTEXT.md"
CARGO_WORKSPACE = REPO_ROOT / "backend" / "Cargo.toml"

# A sentence containing one of these states that something is absent, so the
# backticked names in it must NOT exist (or must not be a dependency).
_NEGATIONS = re.compile(r"\b(no|not|removed)\b", re.IGNORECASE)
_CRATE_BULLET = re.compile(r"^- ((?:\*\*`[a-z0-9_-]+`\*\*(?:, )?)+):(.*)$")
_DEP_NAME = re.compile(r"^[a-z][a-z0-9_-]*$")


def _snapshot(text: str) -> str:
    start = text.index("## Architecture Snapshot")
    end = text.index("\n## ", start + 1)
    return text[start:end]


def _sentences(block: str) -> list[str]:
    """Split on sentence ends, and also at blank lines, headings and bullet
    starts, so a heading such as "do not add code here" never runs into the
    sentence after it."""
    segments: list[list[str]] = [[]]
    for line in block.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith(("- ", "#", "**", ">")):
            segments.append([])
        if stripped:
            segments[-1].append(stripped)
    out: list[str] = []
    for segment in segments:
        flat = " ".join(segment)
        out.extend(s for s in re.split(r"(?<=[.;])\s+", flat) if s)
    return out


def _bullets(snapshot: str) -> list[str]:
    """Join each `- ` bullet with its indented continuation lines."""
    bullets: list[str] = []
    for line in snapshot.splitlines():
        if line.startswith("- "):
            bullets.append(line)
        elif bullets and line.startswith("  ") and line.strip():
            bullets[-1] += " " + line.strip()
        elif not line.strip() or line.startswith(("#", "*", ">")):
            bullets.append("") if bullets and bullets[-1] else None
    return [b for b in bullets if b]


def _load_toml(path: Path) -> dict:
    if tomllib is None:
        pytest.skip("tomllib needs Python 3.11+")
    return tomllib.loads(path.read_text(encoding="utf-8"))


def _workspace_crates() -> dict[str, Path]:
    members = _load_toml(CARGO_WORKSPACE)["workspace"]["members"]
    crates = {}
    for member in members:
        manifest = CARGO_WORKSPACE.parent / member / "Cargo.toml"
        crates[_load_toml(manifest)["package"]["name"]] = manifest
    return crates


def _crate_dependencies(manifest: Path) -> set[str]:
    data = _load_toml(manifest)
    deps: set[str] = set()
    for table in ("dependencies", "build-dependencies"):
        deps.update(data.get(table, {}))
    for target in data.get("target", {}).values():
        deps.update(target.get("dependencies", {}))
    return deps


def _dependency_claims(bullet_body: str, own_names: set[str]):
    """Yield (name, negated) for each backticked dependency-shaped token."""
    for sentence in _sentences(bullet_body):
        negated = bool(_NEGATIONS.search(sentence))
        for token in _backticked(sentence):
            if _DEP_NAME.match(token) and token not in own_names:
                yield token, negated


def test_context_md_snapshot_paths_match_the_tree():
    """Paths the snapshot says exist must exist; paths it says are gone must
    not. Both directions failed in #305 (`app/stt/` and `_archive/` were
    described as present long after they were deleted)."""
    snapshot = _snapshot(CONTEXT_MD.read_text(encoding="utf-8"))
    checked = 0
    wrong = []
    for sentence in _sentences(snapshot):
        negated = bool(_NEGATIONS.search(sentence))
        for token in _backticked(sentence):
            if "://" in token or not _is_pathish(token):
                continue
            checked += 1
            if _resolves(token) is negated:
                state = "exists but is described as absent" if negated else "is missing"
                wrong.append(f"{token!r} {state}")
    assert checked >= 8, (
        f"only {checked} paths checked; the extractor is probably broken"
    )
    assert not wrong, "CONTEXT.md Architecture Snapshot is stale: " + "; ".join(wrong)


def test_context_md_snapshot_crates_and_dependencies_match_cargo():
    """Every crate bullet names a workspace member, and every dependency it
    names in backticks is (or, in a negated sentence, is not) in that crate's
    Cargo.toml."""
    snapshot = _snapshot(CONTEXT_MD.read_text(encoding="utf-8"))
    crates = _workspace_crates()
    rust_section = snapshot[
        snapshot.index("**Rust agents") : snapshot.index("**Support layers")
    ]
    bullets = [m for m in map(_CRATE_BULLET.match, _bullets(rust_section)) if m]
    assert len(bullets) >= 2, "no crate bullets found; the snapshot layout changed"

    named = set()
    for match in bullets:
        named |= set(_backticked(match.group(1)))
    assert named == set(crates), (
        f"snapshot names crates {sorted(named)}, workspace has {sorted(crates)}"
    )

    wrong = []
    for match in bullets:
        names = _backticked(match.group(1))
        unknown = [name for name in names if name not in crates]
        assert not unknown, f"snapshot names crates not in the workspace: {unknown}"
        deps = set().union(*(_crate_dependencies(crates[name]) for name in names))
        crate = ", ".join(names)
        for dep, negated in _dependency_claims(match.group(2), set(crates)):
            if (dep in deps) is negated:
                wrong.append(
                    f"{crate} {'depends on' if negated else 'does not depend on'} {dep!r}"
                )
    assert not wrong, "CONTEXT.md crate claims disagree with Cargo.toml: " + "; ".join(
        wrong
    )


def test_the_snapshot_checks_catch_the_old_ort_claim():
    """The dependency check must fail on the text #305 removed."""
    stale = (
        "- **`voice-agent`**: signal rendering (ONNX/`ort` local TTS, SoVITS fallback)."
    )
    match = _CRATE_BULLET.match(stale)
    deps = _crate_dependencies(_workspace_crates()["voice-agent"])
    claims = list(_dependency_claims(match.group(2), set(_workspace_crates())))
    assert claims == [("ort", False)]
    assert "ort" not in deps


# --- paralinguistic figures are labelled as the proxies they are (#226)

BENCHMARK_SUMMARY = REPO_ROOT / "scripts" / "results" / "benchmark_results_summary.md"
_PROXY_FIGURES = re.compile(r"\b(?:0\.953|0\.944|95\.3%|94\.4%)")
_FORMULA_BASELINE = re.compile(r"\b(?:0\.743|74\.3%)")


def _sections(markdown: str) -> list[tuple[str, list[str]]]:
    sections: list[tuple[str, list[str]]] = [("", [])]
    for line in markdown.splitlines():
        if line.startswith("#"):
            sections.append((line, []))
        else:
            sections[-1][1].append(line)
    return sections


def test_tag_precision_tables_in_the_summary_are_labelled_proxies():
    for heading, lines in _sections(BENCHMARK_SUMMARY.read_text(encoding="utf-8")):
        rows = [line for line in lines if line.startswith("|")]
        tag_rows = [
            row
            for row in rows
            if _PROXY_FIGURES.search(row) and "proxy" not in row.lower()
        ]
        if not tag_rows:
            continue
        assert "proxy" in heading.lower(), (heading, tag_rows)
        # The 0.743 "industry baseline" is 0.78x the low-stress proxy, not a
        # system that was run, so no table in these sections presents it.
        assert not [row for row in rows if _FORMULA_BASELINE.search(row)], heading
