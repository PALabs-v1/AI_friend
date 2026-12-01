"""A stand-in for the `claude` CLI, used by the slice 4 harness tests. It makes
no network call.

`FAKE_CLAUDE_CONTROL` names a JSON file: {"intent": str, "rules": [rule]}.
A rule is {"match": text in the prompt, "mode": one of fail | limit_stdout |
limit_stderr | limit_stream | garbage, "times": optional int}. Every
experiment call is appended to `<control>.log`.
"""

import fcntl
import hashlib
import json
import os
import sys

APPRAISAL = "deep appraisal dimensions"
CLASSIFY = "Classify into:"
LIMIT = "You've hit your session limit · resets 3pm"
GARBAGE = "I would rather not give numbers."


def _take(control: str, index: int, times) -> bool:
    """True while a rule with a `times` budget still has uses left."""
    if times is None:
        return True
    with open(f"{control}.{index}.count", "a+") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        handle.seek(0)
        used = len(handle.read())
        if used >= times:
            return False
        handle.write("x")
        return True


def _emit_stream(text: str) -> None:
    event = {
        "type": "stream_event",
        "event": {
            "type": "content_block_delta",
            "delta": {"type": "text_delta", "text": text},
        },
    }
    print(json.dumps(event), flush=True)


def reply_text(prompt: str, kind: str, config: dict) -> str:
    """The stand-in model's answer; `fake_codex_cli.py` gives the same one."""
    if kind == "appraisal":
        value = int(hashlib.sha256(prompt.encode()).hexdigest(), 16) % 200 - 100
        return json.dumps(
            {"goal_congruence": value / 100, "norm_alignment": 1.0, "expectedness": 0.5}
        )
    if kind == "classify":
        return json.dumps(
            {
                "intent": config.get("intent", "CHAT"),
                "goal": "ENGAGE",
                "inferred_valence": 0.0,
                "inferred_arousal": 0.5,
                "implied_goals": [],
            }
        )
    return "okay."


def main() -> int:
    args = sys.argv[1:]
    if args == ["--version"]:
        print(os.environ.get("FAKE_CLAUDE_VERSION", "0.0.0 (fake)"))
        return 0
    model = args[args.index("--model") + 1] if "--model" in args else "fake"
    control = os.environ["FAKE_CLAUDE_CONTROL"]
    with open(control) as handle:
        config = json.load(handle)
    streaming = "stream-json" in args
    if "--output-format" in args and not streaming:  # the provenance probe
        if config.get("probe_fails"):
            print(LIMIT)
            return 1
        print(json.dumps({"is_error": False, "modelUsage": {model: {}}}))
        return 0

    prompt = sys.stdin.read()
    kind = (
        "appraisal"
        if APPRAISAL in prompt
        else "classify"
        if CLASSIFY in prompt
        else "reply"
        if streaming
        else "other"
    )
    mode = None
    for index, rule in enumerate(config.get("rules", [])):
        if rule["match"] in prompt and _take(control, index, rule.get("times")):
            mode = rule["mode"]
            break
    with open(f"{control}.log", "a") as log:
        log.write(json.dumps({"kind": kind, "mode": mode}) + "\n")

    if mode == "fail":
        print(
            "API Error: connection reset", file=sys.stderr if streaming else sys.stdout
        )
        return 1
    if mode == "limit_stdout":
        print(LIMIT)
        return 1
    if mode == "limit_stderr":
        print(LIMIT, file=sys.stderr)
        return 1
    if mode == "limit_stream":
        print(json.dumps({"type": "result", "is_error": True, "result": LIMIT}))
        return 1

    reply = GARBAGE if mode == "garbage" else reply_text(prompt, kind, config)
    if streaming:
        _emit_stream(reply)
    else:
        print(reply)
    return 0


if __name__ == "__main__":
    sys.exit(main())
