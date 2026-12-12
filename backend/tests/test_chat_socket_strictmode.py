"""useChatSocket must not leak a socket under React StrictMode (#317 review).

StrictMode mounts, unmounts and mounts an effect again. With the unmount flag
in a shared ref, the second mount reset it, so the first run's pending ticket
fetch still opened a WebSocket that no cleanup ever closed. This runs the real
hook under Node with React and the ticket fetch stubbed, replays that
sequence, and checks every socket is closed after the final unmount.
"""

from __future__ import annotations

import json
import pathlib
import re
import shutil
import subprocess

import pytest

REPO = pathlib.Path(__file__).resolve().parents[2]
HOOK = REPO / "frontend" / "hooks" / "useChatSocket.js"

HARNESS = r"""
const effects = [];
const useEffect = (fn) => effects.push(fn);
const useRef = (v) => ({ current: v });
const useState = (v) => [v, () => {}];
const useCallback = (fn) => fn;
const pending = [];
const backendWsUrl = () => new Promise((resolve) => pending.push(resolve));
const sockets = [];
class WebSocket {
    static OPEN = 1;
    constructor(url) { this.url = url; this.closed = false; sockets.push(this); }
    close() { if (this.closed) return; this.closed = true; this.onclose && this.onclose(); }
    send() {}
}
globalThis.WebSocket = WebSocket;

__HOOK__

useChatSocket();
const effect = effects[0];
const firstCleanup = effect();   // StrictMode: mount,
firstCleanup();                  // unmount,
const secondCleanup = effect();  // mount again.
pending.forEach((resolve, i) => resolve(`ws://test/${i}`));
await new Promise((r) => setTimeout(r, 0));
const openAfterMount = sockets.filter((s) => !s.closed).length;
secondCleanup();
const openAfterUnmount = sockets.filter((s) => !s.closed).length;
console.log(JSON.stringify({ openAfterMount, openAfterUnmount }));
"""


def _hook_source() -> str:
    src = HOOK.read_text(encoding="utf-8")
    src = re.sub(r"^'use client';\s*", "", src)
    src = re.sub(r"^import .*?;\s*$", "", src, flags=re.MULTILINE)
    return src


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_strictmode_double_mount_leaves_no_socket_open(tmp_path):
    script = tmp_path / "harness.mjs"
    script.write_text(HARNESS.replace("__HOOK__", _hook_source()), encoding="utf-8")
    out = subprocess.run(
        ["node", str(script)], capture_output=True, text=True, timeout=30, check=True
    )
    result = json.loads(out.stdout.strip().splitlines()[-1])
    assert result == {"openAfterMount": 1, "openAfterUnmount": 0}
