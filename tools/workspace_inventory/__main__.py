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


def git_files(repo: Path) -> tuple[set[bytes], set[bytes], str | None]:
    env = dict(os.environ, GIT_OPTIONAL_LOCKS="0", LC_ALL="C")
    try:
        r = subprocess.run(
            ["git", "-C", str(repo), "ls-files", "--cached", "-z"],
            capture_output=True,
            check=True,
            env=env,
        )
        stages = subprocess.run(
            ["git", "-C", str(repo), "ls-files", "--stage", "-z"],
            capture_output=True,
            check=True,
            env=env,
        ).stdout.split(b"\0")
        submodules = {
            row.split(b"\t", 1)[1]
            for row in stages
            if row.startswith(b"160000 ") and b"\t" in row
        }
        return set(r.stdout.split(b"\0")) - {b""}, submodules, None
    except (OSError, subprocess.CalledProcessError) as e:
        return set(), set(), str(e)


def git_snapshot(repo: Path) -> tuple[dict, set[bytes], str | None]:
    """Record repository state and untracked paths without reading their contents."""
    env = dict(os.environ, GIT_OPTIONAL_LOCKS="0", LC_ALL="C")
    try:

        def run(*args: str) -> bytes:
            return subprocess.run(
                ["git", "-C", str(repo), *args],
                capture_output=True,
                check=True,
                env=env,
            ).stdout

        head = run("rev-parse", "HEAD").decode("ascii").strip()
        branch = (
            run("branch", "--show-current").decode("utf-8", "surrogateescape").strip()
        )
        changes = run("status", "--porcelain=v1", "-z", "--untracked-files=all")
        untracked = set(
            run("ls-files", "--others", "--exclude-standard", "-z").split(b"\0")
        ) - {b""}
        return {"head": head, "branch": branch, "dirty": bool(changes)}, untracked, None
    except (OSError, subprocess.CalledProcessError, UnicodeError) as e:
        return {}, set(), str(e)


def inventory(root: Path) -> dict:
    root = root.resolve()
    records: list[dict] = []
    errors: list[dict] = []

    def scan(
        path: Path,
        base: Path,
        tracked: set[bytes] | None,
        untracked: set[bytes] | None = None,
        submodules: set[bytes] | None = None,
    ) -> None:
        rel = path.relative_to(root).as_posix()
        try:
            st = path.lstat()
            record = {"path": rel, "size": st.st_size}
            if tracked is not None:
                git_path = os.fsencode(str(path.relative_to(base)))
                record["tracked"] = git_path in tracked
                if (
                    not stat.S_ISDIR(st.st_mode)
                    and not record["tracked"]
                    and untracked is not None
                ):
                    record["git_state"] = (
                        "untracked" if git_path in untracked else "ignored"
                    )
            if stat.S_ISLNK(st.st_mode):
                record.update(kind="symlink", disposition="excluded: symlink")
            elif stat.S_ISDIR(st.st_mode):
                if tracked is not None and git_path in (submodules or set()):
                    record.update(
                        kind="directory", disposition="excluded: git submodule"
                    )
                elif path.name in SKIP_DIRS or (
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
                        scan(child, base, tracked, untracked, submodules)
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
        tracked, submodules, error = git_files(repo)
        snapshot, untracked, snapshot_error = git_snapshot(repo)
        repositories[name] = {**snapshot, "git_metadata_error": error or snapshot_error}
        if error:
            errors.append(
                {"path": name, "error": "Git tracked-file inventory unavailable"}
            )
        if snapshot_error:
            errors.append({"path": name, "error": "Git working-tree state unavailable"})
        # Fail closed: an unavailable index must not turn a checkout into an
        # archive whose non-Git text files would otherwise be hashed.
        start = len(records)
        scan(repo, repo, tracked, untracked if not snapshot_error else None, submodules)
        discovered = {r["path"] for r in records[start:]}
        excluded_dirs = [
            r["path"] + "/"
            for r in records[start:]
            if r.get("kind") == "directory" and r["disposition"].startswith("excluded:")
        ]
        for raw in sorted(tracked):
            relative = os.fsdecode(raw)
            workspace_path = (Path(name) / relative).as_posix()
            if workspace_path in discovered:
                continue
            if any(workspace_path.startswith(prefix) for prefix in excluded_dirs):
                disposition = "excluded: under excluded directory (presence unknown)"
            elif os.path.lexists(repo / relative):
                disposition = "unobserved: existing tracked path"
                errors.append(
                    {"path": workspace_path, "error": "tracked path not enumerated"}
                )
            else:
                disposition = "missing: tracked path"
            records.append(
                {
                    "path": workspace_path,
                    "tracked": True,
                    "kind": "unknown",
                    "disposition": disposition,
                }
            )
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
    parser.add_argument(
        "--overwrite", action="store_true", help="Replace an existing output file"
    )
    args = parser.parse_args()
    result = inventory(args.workspace)
    flags = (
        os.O_WRONLY
        | os.O_CREAT
        | (os.O_TRUNC if args.overwrite else os.O_EXCL)
        | getattr(os, "O_NOFOLLOW", 0)
    )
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
