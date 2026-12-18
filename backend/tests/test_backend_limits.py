"""Issue #309: heavy routes and the chat socket are capped, the model download
stays off the event loop, and a database failure is a 503 without details."""

import io
import tarfile
import threading
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

import main
from app import config as config_module
from app.api import chat as chat_api
from app.rate_limit import heavy_limiter
from scripts.bootstrap import provision_models as provisioning

AUTH_HEADERS = {"x-backend-key": "test-key"}


@pytest.fixture(autouse=True)
def _auth_env(monkeypatch):
    monkeypatch.setattr(config_module.config_instance, "LAN_ONLY", False)
    monkeypatch.setattr(config_module.config_instance, "BACKEND_ACCESS_KEY", "test-key")


@pytest.fixture
def client():
    return TestClient(main.app)


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("post", "/api/persona/compile"),
        ("post", "/api/persona/dry-run-chat"),
        ("post", "/api/persona/commit"),
        ("post", "/api/voice/validate"),
        ("post", "/api/voice/commit"),
        ("post", "/api/friend/import"),
        ("post", "/api/friend/export"),
        ("get", "/api/memory/recent"),
    ],
)
def test_every_heavy_route_is_rate_limited(client, monkeypatch, method, path):
    monkeypatch.setattr(heavy_limiter, "max_requests", 0)
    heavy_limiter._windows.clear()
    # With the budget spent, the request is refused before any work starts.
    monkeypatch.setitem(heavy_limiter._windows, f"testclient {path}", (1e12, 1))
    response = getattr(client, method)(path, headers=AUTH_HEADERS)
    assert response.status_code == 429


def test_a_database_error_is_a_503_that_names_nothing(client, monkeypatch):
    monkeypatch.setattr(config_module.config_instance, "DATABASE_URL", "postgres://x")
    boom = RuntimeError('password authentication failed for user "secret_user"')
    with patch(
        "app.api.memory.asyncpg.connect", AsyncMock(side_effect=boom), create=True
    ):
        response = client.get("/api/memory/recent", headers=AUTH_HEADERS)
    assert response.status_code == 503
    assert "secret_user" not in response.text


@pytest.mark.parametrize(
    ("messages", "code"),
    [(["x" * (chat_api.MAX_CHAT_CHARS + 1)], 1009), (["hi"] * 21, 1008)],
)
def test_the_chat_socket_closes_on_abuse(client, monkeypatch, messages, code):
    sent = AsyncMock()
    monkeypatch.setattr(chat_api.bridge, "_started", True)
    monkeypatch.setattr(chat_api.bridge, "send", sent)
    with pytest.raises(WebSocketDisconnect) as closed:
        with client.websocket_connect("/api/chat/ws", headers=AUTH_HEADERS) as ws:
            for text in messages:
                ws.send_text(text)
            ws.receive_text()
    assert closed.value.code == code
    assert sent.await_count == len(messages) - 1


@pytest.mark.asyncio
async def test_the_boot_download_runs_off_the_event_loop(monkeypatch):
    threads = []
    monkeypatch.setattr(
        main,
        "ensure_models_provisioned",
        lambda: threads.append(threading.current_thread()),
    )
    backend = main.AIBackend()
    monkeypatch.setattr(backend, "connect_mesh", AsyncMock(return_value=True))
    await backend.initialize()
    assert threads and threads[0] is not threading.current_thread()


def test_the_download_follows_the_release_redirect(tmp_path, monkeypatch):
    payload = io.BytesIO()
    with tarfile.open(fileobj=payload, mode="w:bz2") as tar:
        info = tarfile.TarInfo("release/model.int8.onnx")
        info.size = 5
        tar.addfile(info, io.BytesIO(b"model"))

    def serve(request):
        if request.url.path == "/release":
            return httpx.Response(302, headers={"location": "https://cdn.test/file"})
        return httpx.Response(200, content=payload.getvalue())

    with httpx.Client(transport=httpx.MockTransport(serve)) as fake:
        monkeypatch.setattr(provisioning.httpx, "stream", fake.stream)
        config = {
            "name": "m",
            "url": "https://host.test/release",
            "expected_sha256": "0" * 64,
            "archive_dir_name": "release",
        }
        provisioning._provision_model(config, tmp_path / "models" / "sensevoice")
    assert (
        tmp_path / "models" / "sensevoice" / "model.int8.onnx"
    ).read_bytes() == b"model"
