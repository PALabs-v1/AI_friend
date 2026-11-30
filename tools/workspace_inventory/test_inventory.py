import os
import subprocess
import sys
from pathlib import Path

import pytest

from tools.workspace_inventory.__main__ import ARCHIVES, REPOS, inventory


def test_scope_privacy_links_and_git_tracking(tmp_path: Path):
    for name in REPOS:
        repo = tmp_path / name
        repo.mkdir()
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        subprocess.run(
            [
                "git",
                "-C",
                str(repo),
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@example.invalid",
                "commit",
                "-q",
                "--allow-empty",
                "-m",
                "initial",
            ],
            check=True,
        )
    for name in ARCHIVES:
        (tmp_path / name).mkdir()
    (tmp_path / "prompt.md").write_text("directive")
    repo = tmp_path / "AI_friend"
    (repo / "source.py").write_text("value = 1\n")
    (repo / "deleted.py").write_text("tracked then deleted\n")
    (repo / "models").mkdir()
    (repo / "models" / "deleted.txt").write_text("tracked under excluded directory")
    (repo / ".env").write_text("secret")
    (repo / "node_modules").mkdir()
    (repo / "node_modules" / "hidden.js").write_text("hidden")
    (repo / "asset.bin").write_bytes(b"\x00binary")
    (repo / ".gitignore").write_text("ignored.txt\n")
    (repo / "ignored.txt").write_text("ignored")
    (repo / "untracked.txt").write_text("untracked")
    (repo / "disguised.json").write_bytes(b"\x00binary")
    subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "add",
            "source.py",
            "deleted.py",
            "models/deleted.txt",
            ".env",
            "asset.bin",
            "disguised.json",
        ],
        check=True,
    )
    (repo / "deleted.py").unlink()
    (repo / "models" / "deleted.txt").unlink()
    os.symlink(repo / "source.py", repo / "linked.py")
    (repo / "nested").mkdir()
    (repo / "nested" / "child.py").write_text("not part of the parent")
    commit = subprocess.check_output(
        ["git", "-C", str(repo), "rev-parse", "HEAD"], text=True
    ).strip()
    subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "update-index",
            "--add",
            "--cacheinfo",
            "160000",
            commit,
            "nested",
        ],
        check=True,
    )
    result = inventory(tmp_path)
    rows = {r["path"]: r for r in result["records"]}
    assert not result["errors"]
    assert rows["AI_friend/source.py"]["tracked"] is True
    assert rows["AI_friend/deleted.py"]["disposition"] == "missing: tracked path"
    assert (
        rows["AI_friend/models/deleted.txt"]["disposition"]
        == "excluded: under excluded directory (presence unknown)"
    )
    assert rows["AI_friend/ignored.txt"]["git_state"] == "ignored"
    assert rows["AI_friend/untracked.txt"]["git_state"] == "untracked"
    assert result["repositories"]["AI_friend"]["dirty"] is True
    assert len(rows["AI_friend/source.py"]["sha256"]) == 64
    assert "sha256" not in rows["AI_friend/.env"]
    assert "AI_friend/node_modules/hidden.js" not in rows
    assert "sha256" not in rows["AI_friend/asset.bin"]
    assert rows["AI_friend/disguised.json"]["disposition"] == "excluded: binary content"
    assert rows["AI_friend/linked.py"]["kind"] == "symlink"
    assert rows["AI_friend/linked.py"]["git_state"] == "untracked"
    assert rows["AI_friend/nested"]["disposition"] == "excluded: git submodule"
    assert "AI_friend/nested/child.py" not in rows
    assert rows["prompt.md"]["disposition"] == "hashed"


def test_missing_archive_is_reported(tmp_path: Path):
    result = inventory(tmp_path)
    assert any(e["path"] == "brain-v4" for e in result["errors"])


def test_failed_git_metadata_does_not_hash_checkout(tmp_path: Path):
    repo = tmp_path / "AI_friend"
    repo.mkdir()
    (repo / "private.txt").write_text("sensitive")
    result = inventory(tmp_path)
    row = next(r for r in result["records"] if r["path"] == "AI_friend/private.txt")
    assert "sha256" not in row
    assert row["disposition"] == "excluded: untracked or ignored"
    assert any(e["path"] == "AI_friend" for e in result["errors"])


def test_clean_and_detached_snapshot(tmp_path: Path):
    from tools.workspace_inventory.__main__ import git_snapshot

    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(
        [
            "git",
            "-C",
            str(tmp_path),
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.invalid",
            "commit",
            "-q",
            "--allow-empty",
            "-m",
            "initial",
        ],
        check=True,
    )
    snapshot, _, error = git_snapshot(tmp_path)
    assert error is None and not snapshot["dirty"] and snapshot["branch"]
    subprocess.run(
        ["git", "-C", str(tmp_path), "checkout", "-q", "--detach"], check=True
    )
    snapshot, _, error = git_snapshot(tmp_path)
    assert error is None and not snapshot["dirty"] and snapshot["branch"] == ""


def test_output_requires_explicit_overwrite(tmp_path, monkeypatch):
    from tools.workspace_inventory import __main__ as module

    out = tmp_path / "snapshot.json"
    out.write_text("preserve")
    monkeypatch.setattr(module, "inventory", lambda root: {"records": [], "errors": []})
    monkeypatch.setattr(sys, "argv", ["inventory", str(tmp_path), "--out", str(out)])
    with pytest.raises(FileExistsError):
        module.main()
    assert out.read_text() == "preserve"
    monkeypatch.setattr(
        sys, "argv", ["inventory", str(tmp_path), "--out", str(out), "--overwrite"]
    )
    assert module.main() is False
    assert "records" in out.read_text()
