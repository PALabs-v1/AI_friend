"""Issue #309, the file and data-loss group.

Each test is a way the backend used to leave a file behind, lose a setting, read
the wrong state file, or call a real model when told not to.
"""

import asyncio
import io
import sqlite3
import tarfile
import tempfile
import tomllib
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import config as config_module
from app.api import persona as persona_api
from app.api import voice as voice_api
from app.api.uploads import spool_upload
from app.llm.claude_code_client import ClaudeCodeClient
from app.persona.profile import PersonaProfile
from app.persona.wizard import serialize_persona_toml
from main import app
from scripts import export_friend as ef
from scripts import import_friend as imf

AUTH_HEADERS = {"x-backend-key": "test-key"}


def _upload(*chunks):
    upload = MagicMock()
    upload.read = AsyncMock(side_effect=list(chunks))
    return upload


# --- uploads ---------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [ConnectionError("gone"), asyncio.CancelledError()])
async def test_a_dropped_upload_leaves_no_temp_file(tmp_path, monkeypatch, error):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    with pytest.raises(type(error)):
        await spool_upload(
            _upload(b"RIFF", error), suffix=".wav", limit=100, too_large="big"
        )
    assert list(tmp_path.iterdir()) == []


@pytest.mark.asyncio
async def test_an_oversized_upload_is_413_and_removed(tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    with pytest.raises(HTTPException) as refused:
        await spool_upload(
            _upload(b"x" * 6, b"x" * 6, b""), suffix=".wav", limit=10, too_large="big"
        )
    assert refused.value.status_code == 413
    assert list(tmp_path.iterdir()) == []


@pytest.mark.asyncio
async def test_a_complete_upload_is_returned_whole(tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    path = await spool_upload(
        _upload(b"ab", b"cd", b""), suffix=".bin", limit=10, too_large="big"
    )
    assert path.read_bytes() == b"abcd"


@pytest.mark.asyncio
async def test_a_request_cancelled_while_decoding_leaves_no_temp_file(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(
        voice_api.sf, "read", MagicMock(side_effect=asyncio.CancelledError())
    )
    with pytest.raises(asyncio.CancelledError):
        await voice_api._read_wav(_upload(b"RIFF", b""))
    assert list(tmp_path.iterdir()) == []


# --- import archive size ----------------------------------------------------


def _archive(path, files: dict[str, bytes]):
    with tarfile.open(path, "w:gz") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(f"friend_export/{name}")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))


@pytest.mark.parametrize(
    ("limit", "value"), [("MAX_UNPACKED_BYTES", 1000), ("MAX_ARCHIVE_MEMBERS", 1)]
)
def test_an_archive_that_unpacks_too_big_writes_nothing(
    tmp_path, monkeypatch, limit, value
):
    monkeypatch.setattr(imf, limit, value)
    _archive(tmp_path / "a.tar.gz", {"one": b"\0" * 800, "two": b"\0" * 800})
    out = tmp_path / "out"
    out.mkdir()
    with pytest.raises(ValueError, match="refusing to extract"):
        imf._extract_archive(tmp_path / "a.tar.gz", str(out))
    assert list(out.iterdir()) == []


def test_an_ordinary_archive_still_unpacks(tmp_path):
    _archive(tmp_path / "a.tar.gz", {"manifest.json": b"{}"})
    imf._extract_archive(tmp_path / "a.tar.gz", str(tmp_path / "out"))
    assert (tmp_path / "out" / "friend_export" / "manifest.json").read_bytes() == b"{}"


# --- durable state lives where the agent reads it ----------------------------


def _value_db(path, value):
    con = sqlite3.connect(path)
    con.execute("create table t (v text)")
    con.execute("insert into t values (?)", (value,))
    con.commit()
    con.close()


def _value(path):
    con = sqlite3.connect(path)
    try:
        return con.execute("select v from t").fetchone()[0]
    finally:
        con.close()


def test_backup_and_restore_use_the_deployment_state_file(tmp_path, monkeypatch):
    data, cwd = tmp_path / "data", tmp_path / "cwd"
    data.mkdir()
    cwd.mkdir()
    monkeypatch.chdir(cwd)
    monkeypatch.setattr(config_module.config_instance, "IDENTITY_BASE_PATH", str(data))
    _value_db(data / "state_cache.db", "live")

    out = tmp_path / "export"
    out.mkdir()
    assert ef._export_identity_and_state(out)["state_cache.db"] is True
    assert _value(out / "state_cache.db") == "live"

    (data / "state_cache.db").unlink()
    assert imf._import_identity_and_state(out, force=True)["state_cache.db"] is True
    assert _value(data / "state_cache.db") == "live"
    assert not (cwd / "state_cache.db").exists()


# --- persona ----------------------------------------------------------------


def test_every_profile_field_survives_serialization():
    profile = PersonaProfile(name="T", adrenaline_halflife_s=300.0)
    written = tomllib.loads(serialize_persona_toml(profile))
    assert written["adrenaline_halflife_s"] == 300.0
    assert set(profile.model_dump()) - {"speaking_style"} <= set(written)


@pytest.fixture
def commit(tmp_path, monkeypatch):
    """Commit a profile with the persona files configured outside the repo."""
    monkeypatch.setattr(config_module.config_instance, "LAN_ONLY", False)
    monkeypatch.setattr(config_module.config_instance, "BACKEND_ACCESS_KEY", "test-key")
    repo = tmp_path / "repo"
    repo.mkdir()
    paths = {
        "REPO_ROOT": repo,
        "PERSONA_PATH": tmp_path / "volume" / "persona.toml",
        "BIOGRAPHY_PATH": tmp_path / "volume" / "story" / "biography.md",
        "ENV_PATH": repo / ".env",
    }
    for name, value in paths.items():
        monkeypatch.setattr(persona_api, name, value)

    def send(profile, force=False):
        body = {
            "profile": profile.model_dump(),
            "biography_markdown": "# T",
            "force": force,
        }
        return TestClient(app).post(
            "/api/persona/commit", json=body, headers=AUTH_HEADERS
        )

    send.paths = paths
    return send


def test_commit_works_with_persona_files_outside_the_repo(commit):
    saved = commit(PersonaProfile(name="T"))
    assert saved.status_code == 200, saved.text
    assert saved.json()["persona_path"] == str(commit.paths["PERSONA_PATH"])
    assert commit.paths["BIOGRAPHY_PATH"].read_text() == "# T"
    assert str(commit.paths["PERSONA_PATH"]) in commit.paths["ENV_PATH"].read_text()
    # The overwrite guard reports the same path without crashing.
    assert commit(PersonaProfile(name="T")).status_code == 409


def test_commit_obeys_the_value_screen_when_it_is_on(commit, monkeypatch):
    profile = PersonaProfile(name="T", adaptive_traits=["manipulative"])
    monkeypatch.setattr(
        config_module.config_instance, "PERSONA_VALUE_SCREEN_ENABLED", True
    )
    refused = commit(profile)
    assert refused.status_code == 422
    assert refused.json()["detail"]["fields"] == ["adaptive_traits"]
    assert not commit.paths["PERSONA_PATH"].exists()

    monkeypatch.setattr(
        config_module.config_instance, "PERSONA_VALUE_SCREEN_ENABLED", False
    )
    assert commit(profile).status_code == 200


# --- mock mode ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_mock_mode_starts_no_claude_process(monkeypatch):
    monkeypatch.setattr(config_module.config_instance, "MOCK_LLM_TEXT", True)
    spawn = AsyncMock(side_effect=AssertionError("a real process was started"))
    client = ClaudeCodeClient(executable="claude", timeout=1, popen=spawn)
    assert await client.generate("hello")
    assert [chunk async for chunk in client.generate_stream("hello")]
    spawn.assert_not_called()
