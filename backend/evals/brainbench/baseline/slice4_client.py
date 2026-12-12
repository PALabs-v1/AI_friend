"""The model client a slice 4 run uses: the real `ClaudeCodeClient`, or the
harness's `CodexClient` (D-086), plus counted retries (D-055) and a hard stop on
a usage limit (D-054).

The product client is not changed. It raises `ModelUnavailable` or
`ModelTimeout` on failure and drops the CLI's output, so this module reads that
output through the client's own `popen` hook.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import re
import tempfile
import time
from collections import deque
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from typing import Any

from app.llm.claude_code_client import ClaudeCodeClient

# `GENERATE_ERROR` and `STREAM_ERROR` are the two texts this wrapper returns
# when no attempt succeeds (CodexClient also returns them instead of raising).
from evals.brainbench.baseline.slice4_codex import (
    GENERATE_ERROR,
    STREAM_ERROR,
    CodexClient,
)

MAX_RETRIES = 2
# Backstop for a failure whose text LIMIT_RE does not know: this many calls
# in a row that fail every attempt stop the run.
EXHAUSTED_CALLS_BEFORE_STOP = 3

# Wording taken from the message strings inside the installed CLI (2.1.332).
# Which stream the CLI prints them on has not been observed, so every stream
# is searched.
_LIMIT_WORDS = (
    r"you(?:'|’)ve hit your (?:[\w-]+ )?limit"
    r"|(?:usage|session|weekly|spend|credit|budget|fast|fable) limit reached"
    r"|reached your (?:[\w-]+ )?usage limits?"
    r"|credit balance (?:is )?too low"
    r"|quota exceeded"  # Codex CLI 0.167.1
)
# Applied to the output of a failed call.
LIMIT_RE = re.compile(_LIMIT_WORDS, re.IGNORECASE)
# Applied to a successful call: only a short reply that opens with the notice,
# so a reply that merely mentions limits does not stop the run.
NOTICE_RE = re.compile(
    r"^\W*(?:claude(?: ai)? |you (?:have )?)?(?:" + _LIMIT_WORDS + r")",
    re.IGNORECASE,
)
_NOTICE_MAX_CHARS = 300
_TAIL_CHARS = 4000


class _Capture:
    """What the CLI printed during one attempt."""

    def __init__(self) -> None:
        self.lines: deque[bytes] = deque(maxlen=60)
        self.process: Any = None
        self.errfile: Any = None
        self.result_error = False

    def add(self, data: bytes | None) -> None:
        if not data:
            return
        self.lines.append(data[-_TAIL_CHARS:])
        if b'"type"' in data and b'"result"' in data:
            try:
                event = json.loads(data)
            except ValueError:
                return
            if event.get("type") == "result" and event.get("is_error"):
                self.result_error = True

    @property
    def returncode(self) -> int | None:
        return None if self.process is None else self.process.returncode

    def text(self) -> str:
        parts = list(self.lines)
        if self.errfile is not None:
            self.errfile.seek(0)
            parts.append(self.errfile.read()[-_TAIL_CHARS:])
        return b"\n".join(parts).decode(errors="replace")[-_TAIL_CHARS:]

    def close(self) -> None:
        if self.errfile is not None:
            self.errfile.close()


_CAPTURE: ContextVar[_Capture | None] = ContextVar("slice4_capture", default=None)


class _TappedReader:
    def __init__(self, inner: Any, capture: _Capture) -> None:
        self._inner, self._capture = inner, capture

    async def readline(self) -> bytes:
        line = await self._inner.readline()
        self._capture.add(line)
        return line


class _TappedProcess:
    def __init__(self, inner: Any, capture: _Capture) -> None:
        self._inner, self._capture = inner, capture

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    @property
    def stdout(self) -> Any:
        return _TappedReader(self._inner.stdout, self._capture)

    async def communicate(self, data: bytes | None = None) -> tuple[bytes, bytes]:
        out, err = await self._inner.communicate(data)
        self._capture.add(out)
        self._capture.add(err)
        return out, err


async def _capturing_popen(*args: Any, **kwargs: Any) -> Any:
    capture = _CAPTURE.get()
    if capture is None:
        return await asyncio.create_subprocess_exec(*args, **kwargs)
    # The client discards stderr when streaming. A file keeps it without the
    # deadlock an unread pipe could cause.
    if kwargs.get("stderr") == asyncio.subprocess.DEVNULL:
        # Read after the call ends; _Capture.close() closes it.
        capture.errfile = tempfile.TemporaryFile()  # noqa: SIM115
        kwargs["stderr"] = capture.errfile
    process = await asyncio.create_subprocess_exec(*args, **kwargs)
    capture.process = _TappedProcess(process, capture)
    return capture.process


class GuardedClient:
    """Every call is pinned to one model, logged per attempt and retried at
    most `MAX_RETRIES` times. After a stop, no further CLI call is made.

    Streaming replies are collected in full before they are passed on, so a
    failed stream can be retried without sending half a reply twice.
    """

    supports_incremental_streaming = True

    def __init__(
        self,
        model: str,
        tag: dict[str, Any],
        *,
        executable: str,
        timeout: float,
        retry_delays: tuple[float, ...] = (2.0, 5.0),
        provider: str = "claude",
    ) -> None:
        build = {"claude": ClaudeCodeClient, "codex": CodexClient}[provider]
        self.inner = build(
            model=model, executable=executable, timeout=timeout, popen=_capturing_popen
        )
        self.tag = tag
        self.retry_delays = retry_delays
        self.calls: list[dict[str, Any]] = []
        self.turn_marker = 0
        self.stop_reason: str | None = None
        self.stop_detail = ""
        self._ids = itertools.count(1)
        self._exhausted_streak = 0

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)

    def _stop(self, reason: str, detail: str) -> None:
        if self.stop_reason is None:
            self.stop_reason, self.stop_detail = reason, detail[-600:]

    async def _call(
        self,
        kind: str,
        role: Any,
        prompt: str,
        system: str | None,
        caller_model: str | None,
        once: Callable[[], Awaitable[list[str]]],
    ) -> list[str] | None:
        """The reply's chunks, or None when no attempt succeeded."""
        call_id = next(self._ids)
        for attempt in range(1, MAX_RETRIES + 2):
            if self.stop_reason is not None:
                return None
            record = {
                "call_id": call_id,
                "attempt": attempt,
                "kind": kind,
                "role": str(getattr(role, "value", role)) if role else None,
                "model_requested": self.inner.model,
                "model_asked_by_caller_overridden": caller_model,
                "temperature": "not_settable_cli_default",
                "turn_index": self.turn_marker,
                "prompt_chars": len(prompt),
                "system_chars": len(system or ""),
                **self.tag,
            }
            capture, started = _Capture(), time.monotonic()
            token = _CAPTURE.set(capture)
            chunks: list[str] = []
            error = None
            try:
                chunks = await once()
            except asyncio.CancelledError:
                # The caller gave up (a newer turn, or the run ending). That is
                # not a model failure; a cancelled appraisal is still caught by
                # the per-turn appraisal check.
                record.update(failed=False, cancelled=True, returncode=None)
                record["seconds"] = round(time.monotonic() - started, 3)
                self.calls.append(record)
                capture.close()
                raise
            except Exception as exc:
                error = repr(exc)
            finally:
                _CAPTURE.reset(token)

            text = "".join(chunks)
            sentinel = GENERATE_ERROR if kind == "generate" else STREAM_ERROR
            failed = (
                error is not None
                or capture.returncode not in (0, None)
                or capture.result_error
                or not text.strip()
                or (bool(chunks) and chunks[-1] == sentinel)
            )
            breach = getattr(self.inner, "breach", None)
            usage = getattr(self.inner, "last_usage", None)
            if usage and not failed:
                record["usage"] = usage
            notices = getattr(self.inner, "last_notices", None)
            if notices:
                record["cli_notices"] = list(notices)
            output = capture.text() if failed else ""
            capture.close()
            limit = (failed and LIMIT_RE.search(f"{output}\n{text}")) or (
                not failed and len(text) <= _NOTICE_MAX_CHARS and NOTICE_RE.search(text)
            )
            record.update(
                failed=failed or bool(limit),
                cancelled=False,
                returncode=capture.returncode,
                seconds=round(time.monotonic() - started, 3),
                out_chars=len(text),
                error=error,
            )
            if record["failed"]:
                record["diagnostic"] = (output or text)[-600:]
                record["failed_prompt"] = prompt
                record["failed_system"] = system
            self.calls.append(record)
            if breach:  # never retry, and never use what such a call returned
                self._stop("isolation_breach", breach)
                return None
            if limit:
                self._stop("usage_limit", output or text)
                return None
            if not failed:
                self._exhausted_streak = 0
                return chunks
            if attempt <= MAX_RETRIES:
                await asyncio.sleep(
                    self.retry_delays[min(attempt, len(self.retry_delays)) - 1]
                )
        self._exhausted_streak += 1
        if self._exhausted_streak >= EXHAUSTED_CALLS_BEFORE_STOP:
            self._stop("repeated_failures", self.calls[-1].get("diagnostic", ""))
        return None

    async def generate(
        self, prompt, system=None, model=None, options_override=None, role=None
    ) -> str:
        async def once() -> list[str]:
            # Pipeline roles ask for Ollama model names, which the CLI
            # rejects, so every role is pinned to the one model.
            return [
                await self.inner.generate(
                    prompt,
                    system=system,
                    model=self.inner.model,
                    options_override=options_override,
                    role=role,
                )
            ]

        chunks = await self._call("generate", role, prompt, system, model, once)
        return GENERATE_ERROR if chunks is None else "".join(chunks)

    async def generate_stream(
        self, prompt, system=None, model=None, options_override=None, role=None
    ):
        async def once() -> list[str]:
            return [
                chunk
                async for chunk in self.inner.generate_stream(
                    prompt,
                    system=system,
                    model=self.inner.model,
                    options_override=options_override,
                    role=role,
                )
            ]

        chunks = await self._call("generate_stream", role, prompt, system, model, once)
        for chunk in [STREAM_ERROR] if chunks is None else chunks:
            yield chunk
