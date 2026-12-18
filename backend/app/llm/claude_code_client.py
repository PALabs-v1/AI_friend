"""LLM client backed by the local Claude Code command line."""

import asyncio
import json
import logging
import shutil
import tempfile
from collections.abc import AsyncGenerator, Callable
from contextlib import suppress
from typing import Any

from ..config import Config
from .errors import ModelTimeout, ModelUnavailable
from .model_roles import ModelRole
from .role_trace import trace_role

logger = logging.getLogger("claude_code_client")

_IGNORED_OPTION_KEYS: set[str] = set()


class ClaudeCodeClient:
    """Run non-interactive Claude Code requests without a hosted SDK."""

    supports_incremental_streaming = True

    def __init__(
        self,
        model: str | None = None,
        *,
        executable: str | None = None,
        timeout: float | None = None,
        popen: Callable[..., Any] | None = None,
    ):
        self.model = model
        self.executable = executable or Config.CLAUDE_CODE_EXECUTABLE
        self.timeout = timeout or Config.CLAUDE_CODE_TIMEOUT_SECONDS
        self._popen = popen
        self._workdir: str | None = None

    def _command(
        self,
        *,
        system: str | None = None,
        model: str | None = None,
        streaming: bool = False,
    ) -> list[str]:
        command = [
            self.executable,
            "--print",
            "--no-session-persistence",
            "--tools",
            "",
            "--permission-prompts",
            "none",
        ]
        if system:
            command.extend(["--system-prompt", system])
        if model or self.model:
            command.extend(["--model", model or self.model or ""])
        if streaming:
            # Verified against the installed CLI: stream-json in print mode is
            # rejected without --verbose ("requires --verbose").
            command.extend(
                [
                    "--output-format",
                    "stream-json",
                    "--include-partial-messages",
                    "--verbose",
                ]
            )
        return command

    def _log_ignored_options(self, options_override: dict[str, Any] | None) -> None:
        if not options_override:
            return
        keys = set(options_override)
        new_keys = keys - _IGNORED_OPTION_KEYS
        if new_keys:
            logger.debug(
                "Claude Code CLI ignores unsupported options_override keys: %s",
                ", ".join(sorted(new_keys)),
            )
            _IGNORED_OPTION_KEYS.update(new_keys)

    def _neutral_cwd(self) -> str:
        """An empty directory to run the CLI from.

        Claude Code reads CLAUDE.md and project settings from its working
        directory. Run from the repo, the model answers under this project's
        rules (it opened a reply with the triage block) and a "workspace not
        trusted" warning reaches stdout. A frontier test tier must see only
        the system prompt and the prompt it is given.
        """
        if self._workdir is None:
            self._workdir = tempfile.mkdtemp(prefix="claude-code-client-")
        return self._workdir

    async def _create_process(self, *args: Any, **kwargs: Any) -> Any:
        popen = self._popen or asyncio.create_subprocess_exec
        kwargs.setdefault("cwd", self._neutral_cwd())
        return await popen(*args, **kwargs)

    def _deadline(self) -> float:
        return asyncio.get_running_loop().time() + self.timeout

    def _remaining(self, deadline: float) -> float:
        remaining = deadline - asyncio.get_running_loop().time()
        if remaining <= 0:
            raise TimeoutError
        return remaining

    async def _terminate(self, process: Any) -> None:
        """Kill and reap the child if it is still running.

        Runs from `finally`, so it also runs on cancellation (barge-in) and
        when a stream consumer stops early. Reaping is shielded so a second
        cancellation cannot leave a zombie behind.
        """
        if process is None or process.returncode is not None:
            return
        with suppress(ProcessLookupError):
            process.kill()
        with suppress(Exception):
            await asyncio.shield(process.wait())

    async def _feed_stdin(self, process: Any, data: bytes) -> None:
        """Write the prompt and close stdin.

        Runs beside the stdout reader, so a child that fills its stdout pipe
        before reading all of stdin cannot block the write forever. A child
        that exits early closes the pipe; that is reported by its exit code.
        """
        try:
            process.stdin.write(data)
            await process.stdin.drain()
        except OSError:
            pass
        finally:
            with suppress(OSError):
                process.stdin.close()

    async def generate(
        self,
        prompt: str,
        system: str | None = None,
        model: str | None = None,
        options_override: dict[str, Any] | None = None,
        role: ModelRole | None = None,
    ) -> str:
        self._log_ignored_options(options_override)
        trace_role("claude_code", role, model or self.model)
        if getattr(Config, "MOCK_LLM_TEXT", False):
            return "I am glad we are chatting, my friend. What should we work on next?"
        process = None
        deadline = self._deadline()
        try:
            process = await asyncio.wait_for(
                self._create_process(
                    *self._command(system=system, model=model),
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                ),
                timeout=self._remaining(deadline),
            )
            stdout, stderr = await asyncio.wait_for(
                process.communicate(prompt.encode()), timeout=self._remaining(deadline)
            )
        except TimeoutError as exc:
            logger.warning("[Claude Code] generate timed out")
            raise ModelTimeout("Claude Code did not answer in time") from exc
        except OSError as exc:
            logger.warning("[Claude Code] generate failed: %s", type(exc).__name__)
            raise ModelUnavailable(f"Claude Code could not run: {exc}") from exc
        finally:
            await self._terminate(process)
        if process.returncode != 0:
            logger.warning(
                "[Claude Code] generate failed with exit code %s: %s",
                process.returncode,
                stderr.decode(errors="replace")[-400:],
            )
            raise ModelUnavailable(f"Claude Code exited with code {process.returncode}")
        return stdout.decode(errors="replace").strip()

    async def generate_stream(
        self,
        prompt: str,
        system: str | None = None,
        model: str | None = None,
        options_override: dict[str, Any] | None = None,
        role: ModelRole | None = None,
    ) -> AsyncGenerator[str, None]:
        self._log_ignored_options(options_override)
        trace_role("claude_code", role, model or self.model)
        if getattr(Config, "MOCK_LLM_TEXT", False):
            # No real call in mock mode, the same promise the other clients make.
            yield "I'm thinking about our conversation, my friend."
            return
        process = None
        writer: asyncio.Task | None = None
        deadline = self._deadline()
        try:
            process = await asyncio.wait_for(
                self._create_process(
                    *self._command(system=system, model=model, streaming=True),
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL,
                ),
                timeout=self._remaining(deadline),
            )
            writer = asyncio.create_task(self._feed_stdin(process, prompt.encode()))

            while True:
                line = await asyncio.wait_for(
                    process.stdout.readline(), timeout=self._remaining(deadline)
                )
                if not line:
                    break
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if event.get("type") != "stream_event":
                    continue
                detail = event.get("event", {})
                delta = detail.get("delta", {})
                if (
                    detail.get("type") == "content_block_delta"
                    and delta.get("type") == "text_delta"
                    and delta.get("text")
                ):
                    yield delta["text"]

            await asyncio.wait_for(process.wait(), timeout=self._remaining(deadline))
        except TimeoutError as exc:
            logger.warning("[Claude Code] generate_stream timed out")
            raise ModelTimeout("Claude Code did not answer in time") from exc
        except OSError as exc:
            logger.warning(
                "[Claude Code] generate_stream failed: %s", type(exc).__name__
            )
            raise ModelUnavailable(f"Claude Code could not run: {exc}") from exc
        finally:
            # Also runs on CancelledError and on GeneratorExit, when the
            # consumer stops reading before the reply ends.
            if writer is not None and not writer.done():
                writer.cancel()
            await self._terminate(process)
        if process.returncode != 0:
            logger.warning(
                "[Claude Code] generate_stream failed with exit code %s",
                process.returncode,
            )
            raise ModelUnavailable(f"Claude Code exited with code {process.returncode}")

    async def describe_image(
        self,
        image_b64: str,
        prompt: str = "What do you see?",
        model: str | None = None,
        role: ModelRole | None = None,
    ) -> str | None:
        """Return None because this text-only CLI adapter has no image input path."""
        trace_role("claude_code", role, model or self.model)
        return None

    async def check_health(self) -> bool:
        process = None
        deadline = self._deadline()
        try:
            process = await asyncio.wait_for(
                self._create_process(
                    self.executable,
                    "--version",
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.DEVNULL,
                ),
                timeout=self._remaining(deadline),
            )
            await asyncio.wait_for(process.wait(), timeout=self._remaining(deadline))
            return process.returncode == 0
        except (TimeoutError, OSError):
            return False
        finally:
            await self._terminate(process)

    async def close(self) -> None:
        """No persistent subprocesses are kept; remove the neutral directory."""
        if self._workdir is not None:
            shutil.rmtree(self._workdir, ignore_errors=True)
            self._workdir = None
