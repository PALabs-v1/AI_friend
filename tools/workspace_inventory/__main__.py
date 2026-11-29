"""Inventory declared workspace roots without following links or reading secrets."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import stat
import subprocess
from pathlib import Path

REPOS = ("AI_friend", "benchmarks", "brain-research", "partnerships", "website")
ARCHIVES = ("AI_friend-research-data", "brain-v4")
SKIP_DIRS = {
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "target",
    "__pycache__",
    ".next",
    ".vercel",
    ".repo-intel",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".benchmarks",
    "models",
    "personal",
}
TEXT = {
    ".md",
    ".txt",
    ".py",
    ".rs",
    ".js",
    ".jsx",
    ".ts",
    ".tsx",
    ".mjs",
    ".json",
    ".jsonl",
    ".csv",
    ".tsv",
    ".toml",
    ".yml",
    ".yaml",
    ".sql",
    ".sh",
    ".xml",
    ".html",
    ".css",
    ".ipynb",
    ".conf",
    ".ini",
    ".cfg",
    ".ps1",
    ".bat",
    ".cff",
    ".rst",
    ".xsd",
    ".example",
}
SENSITIVE_SUFFIXES = {".pem", ".key", ".p12", ".pfx", ".db", ".sqlite", ".sqlite3"}


def sensitive(name: str) -> bool:
    n = name.lower()
    return (
        n == ".env"
        or n.startswith(".env.")
        and n != ".env.example"
        or n
        in {"credentials", "credentials.json", "secrets.json", "id_rsa", "id_ed25519"}
        or Path(n).suffix in SENSITIVE_SUFFIXES
    )


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def git_files(repo: Path) -> tuple[set[bytes], str | None]:
    env = dict(os.environ, GIT_OPTIONAL_LOCKS="0", LC_ALL="C")
    try:
        r = subprocess.run(
            ["git", "-C", str(repo), "ls-files", "--cached", "-z"],
            capture_output=True,
            check=True,
            env=env,
        )
        return set(r.stdout.split(b"\0")) - {b""}, None
    except (OSError, subprocess.CalledProcessError) as e:
        return set(), str(e)


def inventory(root: Path) -> dict:
    root = root.resolve()
    records: list[dict] = []
    errors: list[dict] = []

    def scan(path: Path, base: Path, tracked: set[bytes] | None) -> None:
        rel = path.relative_to(root).as_posix()
        try:
            st = path.lstat()
            record = {"path": rel, "size": st.st_size}
            if tracked is not None:
                record["tracked"] = os.fsencode(str(path.relative_to(base))) in tracked
            if stat.S_ISLNK(st.st_mode):
                record.update(kind="symlink", disposition="excluded: symlink")
            elif stat.S_ISDIR(st.st_mode):
                if path.name in SKIP_DIRS or (
                    path.name == "worktrees" and path.parent.name == ".claude"
                ):
                    record.update(
                        kind="directory",
                        disposition="excluded: generated, dependency, private or repository metadata",
                    )
                else:
                    record.update(kind="directory", disposition="enumerated")
                    records.append(record)
                    with os.scandir(path) as entries:
                        children = sorted(
                            (Path(e.path) for e in entries),
                            key=lambda p: os.fsencode(p.name),
                        )
                    for child in children:
                        scan(child, base, tracked)
                    return
            elif not stat.S_ISREG(st.st_mode):
                record.update(kind="other", disposition="excluded: special file")
            elif sensitive(path.name):
                record.update(
                    kind="file", disposition="excluded: potentially sensitive"
                )
            elif tracked is not None and not record["tracked"]:
                record.update(kind="file", disposition="excluded: untracked or ignored")
            elif path.suffix.lower() not in TEXT and path.name not in {
                "Makefile",
                "Dockerfile",
                ".gitignore",
                ".gitattributes",
                ".editorconfig",
            }:
                record.update(
                    kind="file", disposition="excluded: binary or unrecognized format"
                )
            else:
                with path.open("rb") as f:
                    binary = b"\0" in f.read(8192)
                if binary:
                    record.update(kind="file", disposition="excluded: binary content")
                else:
                    record.update(
                        kind="file", disposition="hashed", sha256=digest(path)
                    )
            records.append(record)
        except OSError as e:
            errors.append(
                {"path": rel, "error": f"{type(e).__name__}: {e.strerror or str(e)}"}
            )

    repositories = {}
    for name in REPOS:
        repo = root / name
        tracked, error = git_files(repo)
        repositories[name] = {"git_metadata_error": error}
        if error:
            errors.append(
                {"path": name, "error": "Git tracked-file inventory unavailable"}
            )
        # Fail closed: an unavailable index must not turn a checkout into an
        # archive whose non-Git text files would otherwise be hashed.
        scan(repo, repo, tracked)
    for name in ARCHIVES:
        scan(root / name, root / name, None)
    scan(root / "prompt.md", root, None)
    return {
        "workspace": str(root),
        "repositories": repositories,
        "records": records,
        "errors": errors,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument(
        "--out", type=Path, required=True, help="Private local JSON output path"
    )
    args = parser.parse_args()
    result = inventory(args.workspace)
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(args.out, flags, 0o600)
    os.fchmod(fd, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as out:
        json.dump(result, out, ensure_ascii=True, indent=2)
        out.write("\n")
    print(
        f"Recorded {len(result['records'])} entries; {len(result['errors'])} errors; output: {args.out}"
    )
    return bool(result["errors"])


if __name__ == "__main__":
    raise SystemExit(main())
