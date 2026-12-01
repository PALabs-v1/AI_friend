"""A stand-in for the `codex` CLI, used by the slice 4 harness tests. It makes
no network call. Rules come from the same control file as `fake_claude_cli.py`;
modes are fail | limit | quota | garbage | tool | reconnect | dropped | hang.
Every `exec` call but the probe is appended to `<control>.log` with its
arguments and process id. `reconnect_probe` in the control file makes the probe
reconnect too.
"""

import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fake_claude_cli as shared

PROBE = "Reply with the single word ok."
LIMIT = "You've reached your usage limit. Increase your limits to continue using codex."
QUOTA = "Quota exceeded. Check your plan and billing details."
# As seen from Codex 0.167.1 on 2026-12-01 (ids removed).
RECONNECTING = "Reconnecting... 5/5 (unexpected status 403 Forbidden: Unknown error)"
FALLBACK = "Falling back from WebSockets to HTTPS transport."


def emit(event: dict) -> None:
    print(json.dumps(event), flush=True)


def emit_reconnect() -> None:
    emit({"type": "error", "message": RECONNECTING})
    item = {"id": "w", "type": "error", "message": FALLBACK}
    emit({"type": "item.completed", "item": item})


def settings(args: list[str]) -> dict[str, str]:
    pairs = (args[i + 1] for i, a in enumerate(args) if a == "--config")
    return dict(p.split("=", 1) for p in pairs)


def main() -> int:
    args = sys.argv[1:]
    if args == ["--version"]:
        print("codex-cli 0.0.0 (fake)")
        return 0
    control = os.environ["FAKE_CLAUDE_CONTROL"]
    with open(control) as handle:
        config = json.load(handle)
    if args == ["login", "status"]:
        print(config.get("login", "Logged in using ChatGPT"), file=sys.stderr)
        return 0
    if args == ["debug", "models"]:
        entry = {"slug": "gpt-6-luna", "tool_mode": "code_mode_only", "keep": 1}
        print(json.dumps({"models": [entry, {"slug": "another-model"}]}))
        return 0

    assert args[0] == "exec" and args[-1] == "-", args
    prompt = sys.stdin.read()
    if prompt == PROBE:
        if config.get("probe_fails"):
            emit({"type": "turn.failed", "error": {"message": LIMIT}})
            return 1
        reply, mode = "ok", "reconnect" if config.get("reconnect_probe") else None
    else:
        kind = (
            "appraisal"
            if shared.APPRAISAL in prompt
            else "classify"
            if shared.CLASSIFY in prompt
            else "other"
        )
        mode = None
        for index, rule in enumerate(config.get("rules", [])):
            if rule["match"] in prompt and shared._take(
                control, index, rule.get("times")
            ):
                mode = rule["mode"]
                break
        given = settings(args)
        instructions = given.get("model_instructions_file")
        catalog = json.loads(Path(json.loads(given["model_catalog_json"])).read_text())
        with open(f"{control}.log", "a") as log:
            entry = {"kind": kind, "mode": mode, "args": args, "catalog": catalog}
            entry["pid"] = os.getpid()
            if instructions:
                entry["system"] = Path(json.loads(instructions)).read_text()
            log.write(json.dumps(entry) + "\n")
        reply = shared.reply_text(prompt, kind, config)

    emit({"type": "thread.started", "thread_id": "t"})
    emit({"type": "turn.started"})
    if mode == "fail":
        print("stream disconnected before completion", file=sys.stderr)
        return 1
    if mode in ("limit", "quota"):
        message = LIMIT if mode == "limit" else QUOTA
        emit({"type": "turn.failed", "error": {"message": message}})
        return 1
    if mode == "tool":
        item = {"id": "c", "type": "command_execution", "command": "ls"}
        emit({"type": "item.started", "item": item})
    if mode == "hang":
        time.sleep(120)
    if mode in ("reconnect", "dropped"):
        emit_reconnect()
    if mode == "dropped":  # exit code 0, but the turn never finished
        return 0
    if mode == "garbage":
        reply = shared.GARBAGE
    emit(
        {
            "type": "item.completed",
            "item": {"id": "m", "type": "agent_message", "text": reply},
        }
    )
    emit({"type": "turn.completed", "usage": {"input_tokens": 3, "output_tokens": 2}})
    return 0


if __name__ == "__main__":
    sys.exit(main())
