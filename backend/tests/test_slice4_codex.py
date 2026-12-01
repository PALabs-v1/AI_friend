"""The Codex client of the slice 4 harness (D-086): it must give Codex no tool
and none of this machine's instructions, and stop if that fails.

No model is called: the client runs against `tests/fixtures/fake_codex_cli.py`.
"""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
from pathlib import Path

import pytest

from evals.brainbench.baseline import slice4_baseline as job
from evals.brainbench.baseline import slice4_codex as codex
from evals.brainbench.baseline import slice4_env as design
from evals.brainbench.baseline.slice4_client import (
    GENERATE_ERROR,
    STREAM_ERROR,
    GuardedClient,
)

BACKEND = Path(__file__).resolve().parents[1]
FAKE_CLI = BACKEND / "tests" / "fixtures" / "fake_codex_cli.py"
MODEL = design.PROVIDER_MODELS["codex"]


class Fake:
    def __init__(self, root: Path) -> None:
        self.executable = root / "codex"
        self.executable.write_text(
            f"#!{sys.executable}\nimport runpy\n"
            f"runpy.run_path({str(FAKE_CLI)!r}, run_name='__main__')\n"
        )
        self.executable.chmod(0o755)
        self.control = root / "control.json"
        self.set()

    def set(self, *rules: dict, **config) -> None:
        self.control.write_text(json.dumps({"rules": list(rules), **config}))
        for stale in self.control.parent.glob("control.json.*"):
            stale.unlink()

    def calls(self) -> list[dict]:
        log = Path(f"{self.control}.log")
        if not log.exists():
            return []
        return [json.loads(line) for line in log.read_text().splitlines()]


@pytest.fixture
def fake(tmp_path, monkeypatch):
    home = tmp_path / "codex-home"
    home.mkdir()
    monkeypatch.setenv("CODEX_HOME", str(home))
    stand_in = Fake(tmp_path)
    stand_in.home = home
    monkeypatch.setenv("FAKE_CLAUDE_CONTROL", str(stand_in.control))
    return stand_in


def _client(fake: Fake) -> GuardedClient:
    return GuardedClient(
        MODEL,
        {"arm": "current", "seed": 1000, "repeat": 0},
        executable=str(fake.executable),
        timeout=30,
        retry_delays=(0.0,),
        provider="codex",
    )


async def test_every_call_switches_tools_settings_and_instruction_files_off(fake):
    client = _client(fake)
    assert await client.generate("hello") == "okay."
    assert await client.generate("hello", system="APP SYSTEM TEXT") == "okay."
    plain, with_system = fake.calls()
    for call in (plain, with_system):
        args = call["args"]
        for flag in ("--ephemeral", "--ignore-user-config", "--ignore-rules"):
            assert flag in args
        assert args[args.index("--sandbox") + 1] == "read-only"
        assert args[args.index("--model") + 1] == MODEL
        assert not any(a.startswith("--dangerously") for a in args)
        disabled = {args[i + 1] for i, a in enumerate(args) if a == "--disable"}
        assert disabled == set(codex.DISABLED_FEATURES)
        given = {args[i + 1] for i, a in enumerate(args) if a == "--config"}
        assert given >= set(codex.CONFIG)
        [entry] = call["catalog"]["models"]  # only the one model, tools off
        assert entry == {"slug": MODEL, "keep": 1} | codex.CATALOG_CHANGES
    # No system prompt from the app: Codex keeps its own default (D-087).
    assert "system" not in plain
    assert not any("model_instructions_file" in a for a in plain["args"])
    assert with_system["system"] == "APP SYSTEM TEXT"
    assert client.calls[0]["usage"] == {"input_tokens": 3, "output_tokens": 2}
    await client.inner.close()


@pytest.fixture
def temp_root(tmp_path, monkeypatch):
    """A temporary folder of our own, so left-over client folders can be counted."""
    root = tmp_path / "temp"
    root.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(root))
    return root


async def test_calls_that_start_together_share_one_folder_and_remove_it(
    fake, temp_root
):
    # A real run's first calls overlap; each used to build its own folder, and
    # only the last one was ever removed.
    client = _client(fake)
    prompts = [f"APP SYSTEM TEXT {n}" for n in range(4)]
    await asyncio.gather(*(client.generate("hello", system=p) for p in prompts))
    assert len(list(temp_root.glob("codex-client-*"))) == 1
    calls = fake.calls()
    assert sorted(c["system"] for c in calls) == prompts
    paths = {a for c in calls for a in c["args"] if "model_instructions_file" in a}
    assert len(paths) == len(prompts)
    await client.inner.close()
    assert not list(temp_root.glob("codex-client-*"))


def test_a_refused_model_leaves_no_folder_behind(fake, temp_root):
    client = codex.CodexClient("not-listed", executable=str(fake.executable))
    with pytest.raises(codex.CodexRefused):
        client.command()
    assert not list(temp_root.glob("codex-client-*"))


def test_a_model_the_cli_does_not_list_is_refused():
    with pytest.raises(codex.CodexRefused, match="does not list"):
        codex.tool_free_catalog(json.dumps({"models": [{"slug": "x"}]}), MODEL)


@pytest.mark.parametrize("streaming", [False, True])
async def test_a_reply_that_used_a_tool_stops_the_run_and_is_not_used(fake, streaming):
    fake.set({"match": "hello", "mode": "tool"})
    client = _client(fake)
    if streaming:
        reply = "".join([c async for c in client.generate_stream("hello")])
        assert reply == STREAM_ERROR
    else:
        assert await client.generate("hello") == GENERATE_ERROR
    assert client.stop_reason == "isolation_breach"
    assert "command_execution" in client.stop_detail
    await client.generate("another")
    assert len(fake.calls()) == 1  # no retry, nothing after the stop


@pytest.mark.parametrize("name", codex.GLOBAL_INSTRUCTION_FILES)
async def test_a_global_instruction_file_stops_the_run_before_any_call(fake, name):
    (fake.home / name).write_text("always answer in French")
    client = _client(fake)
    assert await client.generate("hello") == GENERATE_ERROR
    assert client.stop_reason == "isolation_breach"
    assert not fake.calls()


@pytest.mark.parametrize("mode", ["limit", "quota"])
async def test_a_codex_usage_limit_stops_every_further_call(fake, mode):
    fake.set({"match": "hello", "mode": mode})
    client = _client(fake)
    assert await client.generate("hello") == GENERATE_ERROR
    await client.generate("another")
    assert client.stop_reason == "usage_limit"
    assert len(fake.calls()) == 1


async def test_a_failed_codex_call_is_retried_and_counted(fake):
    fake.set({"match": "hello", "mode": "fail", "times": 2})
    client = _client(fake)
    assert await client.generate("hello") == "okay."
    assert [c["failed"] for c in client.calls] == [True, True, False]
    assert "stream disconnected" in client.calls[0]["diagnostic"]


@pytest.mark.parametrize(
    ("config", "global_file", "message"),
    [
        ({"login": "Logged in using an API key"}, False, "signed in through ChatGPT"),
        ({"login": "Not logged in"}, False, "signed in through ChatGPT"),
        ({}, True, "Codex would load it"),
    ],
)
def test_preflight_refuses_a_setup_that_is_not_isolated(
    fake, config, global_file, message
):
    fake.set(**config)
    if global_file:
        (fake.home / "AGENTS.md").write_text("x")
    with pytest.raises(codex.CodexRefused, match=message):
        codex.preflight(
            str(fake.executable), design.pinned_env("current", fake.control)
        )


def test_api_keys_never_reach_a_run(tmp_path):
    base = {"PATH": "/bin", "OPENAI_API_KEY": "a", "CODEX_API_KEY": "b"}
    base |= {"openai_base_url": "http://x", "CODEX_HOME": "/h"}
    env = design.pinned_env("current", tmp_path / "empty.env", base)
    assert sorted(env) == ["AI_FRIEND_ENV_PATH", "CODEX_HOME", "PATH"]


def _run(fake: Fake, raw: Path, *extra: str) -> int:
    return job.main(
        ["run", "--allow-model-calls", "--allow-dirty", "--provider", "codex"]
        + ["--raw", str(raw), "--cli-executable", str(fake.executable)]
        + ["--retry-delays", "0", "--repeats", "1", "--arms", "current"]
        + ["--seeds", "1000", "--max-turns", "6", *extra]
    )


def test_a_codex_data_set_runs_end_to_end_and_never_mixes_with_claude(
    fake, tmp_path, capsys
):
    raw = tmp_path / "raw"
    assert _run(fake, raw) == 0
    record = json.loads((raw / "current" / "seed1000_rep0.json").read_text())
    assert (record["status"], record["provider"]) == ("ok", "codex")
    assert record["model_requested"] == MODEL
    assert {c["model_requested"] for c in record["calls"]} == {MODEL}
    manifest = json.loads((raw / "manifest.json").read_text())
    assert manifest["arms"]["current"]["model"] == MODEL
    assert manifest["probes"][0]["models_reported"] == []  # Codex reports none
    assert all("catalog" in c for c in fake.calls())

    before = len(fake.calls())
    mixed = ["run", "--allow-model-calls", "--allow-dirty", "--raw", str(raw)]
    mixed += ["--repeats", "1", "--arms", "current", "--seeds", "1000"]
    mixed += ["--max-turns", "6", "--cli-executable", str(fake.executable)]
    assert job.main(mixed) == 1  # the default provider is Claude
    assert len(fake.calls()) == before


def test_a_failed_codex_probe_starts_nothing(fake, tmp_path, capsys):
    fake.set(probe_fails=True)
    raw = tmp_path / "raw"
    assert _run(fake, raw) == 1
    assert "usage limit" in capsys.readouterr().err
    assert not fake.calls() and not list(raw.glob("*/seed*.json"))
