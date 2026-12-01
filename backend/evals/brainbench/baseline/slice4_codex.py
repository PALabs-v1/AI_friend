"""The Codex CLI as a model client for slice 4 (D-086), with the same face as
`ClaudeCodeClient`.

Codex is an agent: left alone it sends tools, its own sub-agent text, the
user's settings and instruction files. This client turns all of that off, and
stops the run if a reply ever shows a tool at work. When the app sends no
system prompt, Codex keeps its own default instructions, as Claude Code does
(D-087). How the request was checked: `HARNESS.md`.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import tempfile
import threading
from collections.abc import AsyncGenerator, Callable
from pathlib import Path
from typing import Any

# The texts the guard recognises as failures, as `ClaudeCodeClient` returns them.
GENERATE_ERROR = "Error generating response."
STREAM_ERROR = "I'm having trouble thinking right now..."

# Switched off in the model's catalog entry; each of these adds tools or
# agent text to the request.
CATALOG_CHANGES: dict[str, Any] = {
    "tool_mode": "direct",
    "multi_agent_version": None,
    "experimental_supported_tools": [],
    "shell_type": "disabled",
    "apply_patch_tool_type": None,
    "supports_search_tool": False,
    "model_messages": None,
}
CONFIG = (
    "project_doc_max_bytes=0",
    "include_permissions_instructions=false",
    "include_environment_context=false",
    "include_apps_instructions=false",
    "include_collaboration_mode_instructions=false",
    "skills.include_instructions=false",
    'web_search="disabled"',
    "tools.experimental_request_user_input.enabled=false",
    "tools.update_plan.enabled=false",
    'model_reasoning_effort="medium"',  # the model's own default, held fixed
)
DISABLED_FEATURES = (
    "apps",
    "browser_use",
    "browser_use_external",
    "browser_use_full_cdp_access",
    "code_mode_host",
    "collaboration_modes",
    "computer_use",
    "deferred_tool_world_state",
    "goals",
    "hooks",
    "image_generation",
    "in_app_browser",
    "incremental_tools",
    "multi_agent",
    "plugins",
    "prediction_preserve_parent_tools",
    "remote_plugin",
    "shell_snapshot",
    "shell_tool",
    "skill_mcp_dependency_install",
    "skill_search",
    "sleep_tool",
    "tool_search_always_defer_mcp_tools",
    "tool_suggest",
    "unified_exec",
    "view_image",
    "workspace_dependencies",
)
# Anything else among a reply's items means Codex did more than answer.
ALLOWED_ITEMS = frozenset({"agent_message", "reasoning", "error"})
# Codex reads these from its home folder even when user settings are ignored.
GLOBAL_INSTRUCTION_FILES = ("AGENTS.md", "AGENTS.override.md")
PROBE_PROMPT = "Reply with the single word ok."


class CodexRefused(Exception):
    """This machine's Codex setup would not give an isolated call."""


def codex_home(env: dict[str, str]) -> Path:
    return Path(env.get("CODEX_HOME") or Path(env["HOME"]) / ".codex")


def global_instruction_files(env: dict[str, str]) -> list[str]:
    home = codex_home(env)
    return [n for n in GLOBAL_INSTRUCTION_FILES if (home / n).exists()]


def tool_free_catalog(listing: str, model: str) -> dict[str, Any]:
    """The CLI's model list cut down to `model`, with its tools switched off."""
    for entry in json.loads(listing)["models"]:
        if entry.get("slug") == model:
            return {"models": [entry | CATALOG_CHANGES]}
    raise CodexRefused(f"the Codex CLI does not list the model {model!r}")


def read_events(output: str) -> dict[str, Any]:
    """The reply, usage and anything wrong, from `codex exec --json` output.

    A bare `error` event is only a notice: Codex sends one for each lost
    connection ("Reconnecting... 5/5"), then often finishes the turn over
    HTTPS. A call failed if the turn failed or never completed.
    """
    found: dict[str, Any] = {
        "text": "",
        "completed": False,
        "failed": None,
        "foreign_items": [],
        "usage": None,
        "warnings": [],
        "notices": [],
    }
    for line in output.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict):
            continue
        kind, item = event.get("type"), event.get("item") or {}
        if item and item.get("type") not in ALLOWED_ITEMS:
            found["foreign_items"].append(str(item.get("type")))
        if kind == "item.completed" and item.get("type") == "agent_message":
            found["text"] = item.get("text", "")  # the last message is the reply
        elif kind == "item.completed" and item.get("type") == "error":
            found["warnings"].append(str(item.get("message", ""))[:300])
        elif kind == "turn.completed":
            found["completed"], found["usage"] = True, event.get("usage")
        elif kind == "turn.failed":
            found["failed"] = json.dumps(event)[:600]
        elif kind == "error":
            found["notices"].append(str(event.get("message", ""))[:300])
    return found


class CodexClient:
    """Non-interactive `codex exec` calls, one fresh session each."""

    supports_incremental_streaming = True

    def __init__(
        self,
        model: str,
        *,
        executable: str = "codex",
        timeout: float = 120.0,
        popen: Callable[..., Any] | None = None,
        env: dict[str, str] | None = None,
    ) -> None:
        self.model = model
        self.executable = executable
        self.timeout = timeout
        self._popen = popen
        self._env = env  # None means this process's environment
        self._root: Path | None = None
        self._setup = threading.Lock()  # `command` runs on worker threads
        # Set when a call showed this client is not isolated. The run must stop.
        self.breach: str | None = None
        self.last_usage: dict[str, Any] | None = None
        # What Codex reported besides the reply, such as a lost connection.
        # Set just before `_reply` returns, so it belongs to that call.
        self.last_notices: list[str] = []

    def _environment(self) -> dict[str, str]:
        return dict(os.environ) if self._env is None else self._env

    def _workspace(self) -> Path:
        """An empty working folder and the tool-free model list, made once."""
        with self._setup:
            if self._root is None:
                self._root = self._new_workspace()
            return self._root

    def _new_workspace(self) -> Path:
        with tempfile.TemporaryDirectory(prefix="codex-list-") as empty_home:
            # An empty home, so the list is the one built into this CLI.
            listing = subprocess.run(
                [self.executable, "debug", "models"],
                capture_output=True,
                text=True,
                timeout=60,
                env=self._environment() | {"CODEX_HOME": empty_home},
                check=True,
            ).stdout
        catalog = tool_free_catalog(listing, self.model)  # may refuse
        root = Path(tempfile.mkdtemp(prefix="codex-client-"))
        (root / "cwd").mkdir()
        (root / "catalog.json").write_text(json.dumps(catalog))
        return root

    def command(self, system: str | None = None) -> list[str]:
        root = self._workspace()
        settings = [f"model_catalog_json={json.dumps(str(root / 'catalog.json'))}"]
        settings += CONFIG
        if system:
            # A new name per call, so no call can overwrite another's prompt.
            handle, path = tempfile.mkstemp(
                prefix="instructions-", suffix=".md", dir=root
            )
            with os.fdopen(handle, "w") as file:
                file.write(system)
            settings.append(f"model_instructions_file={json.dumps(path)}")
        command = [
            self.executable,
            "exec",
            "--json",
            "--ephemeral",
            "--skip-git-repo-check",
            "--ignore-user-config",
            "--ignore-rules",
            "--sandbox",
            "read-only",
            "--cd",
            str(root / "cwd"),
            "--model",
            self.model,
        ]
        for setting in settings:
            command += ["--config", setting]
        for feature in DISABLED_FEATURES:
            command += ["--disable", feature]
        return [*command, "-"]  # the prompt is read from stdin

    async def _reply(self, prompt: str, system: str | None) -> str | None:
        """The model's text, or None when the call failed."""
        found = global_instruction_files(self._environment())
        if found:
            self.breach = f"Codex would load global instruction files: {found}"
            return None
        popen = self._popen or asyncio.create_subprocess_exec
        process = None
        try:
            command = await asyncio.to_thread(self.command, system)
            process = await popen(
                *command,
                cwd=str(self._workspace() / "cwd"),
                env=self._env,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, _ = await asyncio.wait_for(
                process.communicate(prompt.encode()), timeout=self.timeout
            )
        except (TimeoutError, OSError, subprocess.SubprocessError, CodexRefused):
            self.last_usage, self.last_notices = None, []
            return None
        finally:
            if process is not None and process.returncode is None:
                process.kill()
                await process.wait()
        events = read_events(stdout.decode(errors="replace"))
        self.last_notices = (events["notices"] + events["warnings"])[:8]
        if events["foreign_items"]:
            self.breach = f"a Codex reply used tools: {events['foreign_items']}"
            return None
        self.last_usage = events["usage"]
        if process.returncode != 0 or events["failed"] or not events["completed"]:
            return None
        return events["text"].strip()

    async def generate(
        self, prompt, system=None, model=None, options_override=None, role=None
    ) -> str:
        text = await self._reply(prompt, system)
        return GENERATE_ERROR if text is None else text

    async def generate_stream(
        self, prompt, system=None, model=None, options_override=None, role=None
    ) -> AsyncGenerator[str, None]:
        # `codex exec` reports a reply only once it is complete.
        text = await self._reply(prompt, system)
        yield STREAM_ERROR if text is None else text

    async def describe_image(self, image_b64, prompt="", model=None, role=None):
        return None

    def discard(self) -> None:
        """Remove the working folder."""
        if self._root is not None:
            shutil.rmtree(self._root, ignore_errors=True)
            self._root = None

    async def close(self) -> None:
        self.discard()


def preflight(executable: str, env: dict[str, str]) -> dict[str, str]:
    """Refuse a setup that would bill an API key or add instructions."""

    def cli(*args: str) -> str:
        done = subprocess.run(
            [executable, *args],
            capture_output=True,
            text=True,
            timeout=60,
            env=env,
            check=False,
        )
        return (done.stdout + done.stderr).strip()

    version = cli("--version")
    status = cli("login", "status")
    if "Logged in using ChatGPT" not in status:
        raise CodexRefused("Codex must be signed in through ChatGPT")
    found = global_instruction_files(env)
    if found:
        raise CodexRefused(
            f"remove {found} from the Codex home folder; Codex would load it"
        )
    return {"cli_version": version}
