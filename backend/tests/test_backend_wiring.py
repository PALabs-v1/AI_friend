"""Issue #309, the half-wired group: log format, screen recovery, production secrets."""

import json
import logging
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

import app.vision.links as links_module
import main
from app import config as config_module
from app.config import AppSettings
from app.logging_config import setup_logging

AGENTS = Path(__file__).resolve().parents[1] / "app"


def test_no_service_bypasses_the_shared_log_setup():
    offenders = [
        str(path.relative_to(AGENTS))
        for path in AGENTS.rglob("*.py")
        if "logging.basicConfig(" in path.read_text()
    ]
    assert offenders == []


def test_json_mode_covers_uvicorn_and_stamps_the_record_time(capsys):
    root = logging.getLogger()
    server = logging.getLogger("uvicorn.error")
    saved = (root.handlers[:], root.level, server.handlers[:], server.propagate)
    try:
        server.handlers = [logging.StreamHandler()]
        server.propagate = False
        setup_logging(level=logging.INFO, json_format=True)
        record = server.makeRecord("uvicorn.error", 20, "f", 1, "up", (), None)
        record.created = 0.0
        server.handle(record)
        line = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
        assert line["message"] == "up"
        assert line["timestamp"].startswith("1970-01-01T00:00:00")
    finally:
        root.handlers, root.level, server.handlers, server.propagate = saved


def test_screen_capture_reopens_after_the_display_goes_away():
    dead, alive = MagicMock(), MagicMock()
    dead.monitors = alive.monitors = [{}, {"width": 1}]
    dead.grab.side_effect = RuntimeError("display gone")
    with (
        patch.object(links_module, "mss") as mss,
        patch.object(links_module, "np"),
        patch.object(links_module, "cv2"),
    ):
        mss.mss.side_effect = [dead, alive]
        link = links_module.ScreenLink()
        link._compress_frame = lambda image: b"jpg"
        assert link.capture_frame() is None
        assert link.capture_frame() == b"jpg"
    dead.close.assert_called_once()


def test_production_refuses_a_placeholder_access_key():
    with pytest.raises(ValueError, match="BACKEND_ACCESS_KEY"):
        AppSettings(ENVIRONMENT="production", BACKEND_ACCESS_KEY="your_api_key_here")


def _signaling(monkeypatch, **settings):
    for name, value in settings.items():
        monkeypatch.setattr(config_module.config_instance, name, value)
    monkeypatch.setattr(main, "ensure_models_provisioned", lambda: None)
    backend = main.AIBackend()
    monkeypatch.setattr(backend, "connect_mesh", AsyncMock(return_value=True))
    return backend


@pytest.mark.asyncio
async def test_production_boot_refuses_and_names_every_missing_secret(monkeypatch):
    backend = _signaling(
        monkeypatch,
        ENVIRONMENT="production",
        TRUST_LOOPBACK_CLIENTS=False,
        BACKEND_ACCESS_KEY=None,
        LIVEKIT_API_KEY="",
        LIVEKIT_API_SECRET="s",
    )
    with pytest.raises(RuntimeError) as refused:
        await backend.initialize()
    assert "needs LIVEKIT_API_KEY, BACKEND_ACCESS_KEY." in str(refused.value)
    backend.connect_mesh.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "settings",
    [
        # Same-machine clients need no key, so this deployment does serve.
        {"ENVIRONMENT": "production", "TRUST_LOOPBACK_CLIENTS": True},
        {"ENVIRONMENT": "development", "TRUST_LOOPBACK_CLIENTS": False},
    ],
    ids=["loopback-trusted", "not-production"],
)
async def test_boot_without_an_access_key_where_requests_can_still_work(
    monkeypatch, settings
):
    backend = _signaling(
        monkeypatch,
        BACKEND_ACCESS_KEY=None,
        LIVEKIT_API_KEY="k",
        LIVEKIT_API_SECRET="s",
        **settings,
    )
    await backend.initialize()
    backend.connect_mesh.assert_awaited_once()
