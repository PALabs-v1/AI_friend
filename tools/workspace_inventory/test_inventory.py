import os
import subprocess
from pathlib import Path

from tools.workspace_inventory.__main__ import ARCHIVES, REPOS, inventory


def test_scope_privacy_links_and_git_tracking(tmp_path: Path):
    for name in REPOS:
        repo = tmp_path / name
        repo.mkdir()
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
    for name in ARCHIVES:
        (tmp_path / name).mkdir()
    (tmp_path / "prompt.md").write_text("directive")
    repo = tmp_path / "AI_friend"
    (repo / "source.py").write_text("value = 1\n")
    (repo / ".env").write_text("secret")
    (repo / "node_modules").mkdir()
    (repo / "node_modules" / "hidden.js").write_text("hidden")
    (repo / "asset.bin").write_bytes(b"\x00binary")
    (repo / "disguised.json").write_bytes(b"\x00binary")
    subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "add",
            "source.py",
            ".env",
            "asset.bin",
            "disguised.json",
        ],
        check=True,
    )
    os.symlink(repo / "source.py", repo / "linked.py")
    result = inventory(tmp_path)
    rows = {r["path"]: r for r in result["records"]}
    assert not result["errors"]
    assert rows["AI_friend/source.py"]["tracked"] is True
    assert len(rows["AI_friend/source.py"]["sha256"]) == 64
    assert "sha256" not in rows["AI_friend/.env"]
    assert "AI_friend/node_modules/hidden.js" not in rows
    assert "sha256" not in rows["AI_friend/asset.bin"]
    assert rows["AI_friend/disguised.json"]["disposition"] == "excluded: binary content"
    assert rows["AI_friend/linked.py"]["kind"] == "symlink"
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
