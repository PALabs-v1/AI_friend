"""The frontend's key-attaching proxy forwards only the calls the UI makes.

frontend/app/api/backend/[...path]/route.js attaches BACKEND_ACCESS_KEY to
whatever it forwards. It used to allow whole prefixes such as `api/friend/`,
so anyone who could reach the frontend could call `POST /api/friend/import`
(which can replace the companion's stored data) with the key attached, even
though no screen calls it. The allowlist is now exact (method, path) pairs,
and this test keeps it in step with the calls the frontend source makes.
"""

import pathlib
import re

REPO = pathlib.Path(__file__).resolve().parents[2]
FRONTEND = REPO / "frontend"
ROUTE = FRONTEND / "app" / "api" / "backend" / "[...path]" / "route.js"

_PAIR = re.compile(r"\[\s*'([A-Z]+)'\s*,\s*'([^']+)'\s*\]")
_HELPER_CALL = re.compile(r"\b(apiGet|apiPostJson|apiPostForm)\(\s*[`'\"](/[^`'\"?$]+)")
_DIRECT_CALL = re.compile(r"backendUrl\(\s*'(/[^'?]+)'\s*\)")
_HELPER_METHOD = {"apiGet": "GET", "apiPostJson": "POST", "apiPostForm": "POST"}


def _allowlist() -> set[tuple[str, str]]:
    source = ROUTE.read_text()
    block = source.split("const ALLOWED = [", 1)[1].split("];", 1)[0]
    return set(_PAIR.findall(block))


def _frontend_calls() -> set[tuple[str, str]]:
    calls: set[tuple[str, str]] = set()
    for path in FRONTEND.rglob("*.js*"):
        if "node_modules" in path.parts or ".next" in path.parts or path == ROUTE:
            continue
        source = path.read_text(errors="ignore")
        for helper, url in _HELPER_CALL.findall(source):
            calls.add((_HELPER_METHOD[helper], url.lstrip("/")))
        for match in _DIRECT_CALL.finditer(source):
            following = source[match.end() : match.end() + 200]
            method = re.search(r"method:\s*'([A-Z]+)'", following.split(");", 1)[0])
            calls.add(
                (method.group(1) if method else "GET", match.group(1).lstrip("/"))
            )
    return calls


def test_allowlist_has_exact_entries_only():
    allowed = _allowlist()
    assert allowed, "could not read ALLOWED from route.js"
    assert all(not path.endswith("/") for _, path in allowed)


def test_friend_data_import_and_export_are_not_forwarded():
    forwarded_paths = {path for _, path in _allowlist()}
    assert forwarded_paths, "could not read ALLOWED from route.js"
    assert not any(path.startswith("api/friend") for path in forwarded_paths)


def test_every_frontend_backend_call_is_forwarded():
    calls = _frontend_calls()
    assert calls, "found no backend calls in the frontend source"
    assert calls <= _allowlist()


def test_allowlist_has_no_entries_the_frontend_never_calls():
    assert _allowlist() <= _frontend_calls()
