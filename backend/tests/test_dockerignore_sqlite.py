"""backend/.dockerignore keeps SQLite state out of the images at any depth.

Docker matches a .dockerignore pattern against the whole path from the
context root, so `*.db` excludes `friend.db` but not `data/friend.db`. The
slim and full images `COPY . .`, so a nested database would be baked in.
"""

from __future__ import annotations

import pathlib
import re

import pytest

DOCKERIGNORE = pathlib.Path(__file__).resolve().parents[1] / ".dockerignore"


def _to_regex(pattern: str) -> re.Pattern[str]:
    """Docker's pattern semantics: `**` spans directories, `*` and `?` do not,
    and a pattern that matches a directory excludes everything below it."""
    pattern = pattern.strip("/")
    out = ""
    i = 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out += "(?:.*/)?"
            i += 3
        elif pattern.startswith("**", i):
            out += ".*"
            i += 2
        elif pattern[i] == "*":
            out += "[^/]*"
            i += 1
        elif pattern[i] == "?":
            out += "[^/]"
            i += 1
        else:
            out += re.escape(pattern[i])
            i += 1
    return re.compile(f"{out}(?:/.*)?")


def _excluded(path: str) -> bool:
    excluded = False
    for raw in DOCKERIGNORE.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        negate = line.startswith("!")
        if _to_regex(line.lstrip("!")).fullmatch(path):
            excluded = not negate
    return excluded


@pytest.mark.parametrize(
    "path",
    [
        "friend.db",
        "data/friend.db",
        "data/identity/state.sqlite3",
        "data/friend.db-wal",
        "nested/deep/cache.sqlite",
        "nested/cache.sqlite-shm",
    ],
)
def test_sqlite_files_are_excluded_at_any_depth(path):
    assert _excluded(path), path


@pytest.mark.parametrize(
    "path", ["main.py", "app/state/agent_state.py", "db/schema.sql"]
)
def test_source_files_are_still_sent(path):
    assert not _excluded(path), path
