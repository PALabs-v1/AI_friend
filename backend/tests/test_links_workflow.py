"""The link checker takes all its settings from one long line in
`.github/workflows/links.yml`. A lost space once merged two of them, and the
checker then failed before checking any link (`b768a285`).
"""

from __future__ import annotations

import shlex
from pathlib import Path

WORKFLOW = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "links.yml"


def _arguments() -> list[str]:
    lines = WORKFLOW.read_text().splitlines()
    [line] = [x for x in lines if x.strip().startswith("args:")]
    return shlex.split(line.split("args:", 1)[1])


def test_no_two_link_checker_settings_are_merged():
    merged = [a for a in _arguments() if "--" in a and not a.startswith("--")]
    assert not merged


def test_every_exclusion_has_its_own_value():
    arguments = _arguments()
    flags = [i for i, a in enumerate(arguments) if a in ("--exclude", "--exclude-path")]
    assert flags
    assert not [arguments[i] for i in flags if arguments[i + 1].startswith("--")]
