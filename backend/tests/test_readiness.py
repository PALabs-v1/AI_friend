"""
#229: /health is liveness (always 200), /ready is readiness (503 until the
text chat path is usable). These run CPU-only with fakes in place of NATS:
no broker, no models, no lifespan.
"""

import asyncio

import pytest
from fastapi.testclient import TestClient

import main
from app.api.chat import ChatBridge


class _FakeNats:
    def __init__(self, connected=True, closed=False):
        self.is_connected = connected and not closed
        self.closed = closed

    @property
    def is_closed(self):
        return self.closed

    async def close(self):
        self.closed = True
        self.is_connected = False


@pytest.fixture
def client(monkeypatch):
    # Same reason as test_health_sqlite_fallback.py: TestClient's synthetic
    # host fails the app-wide LAN check, which is not what is under test.
    main.app.dependency_overrides[main.require_lan_client] = lambda: None
    monkeypatch.setattr(main, "_read_sqlite_fallback_sentinel", lambda: None)
    monkeypatch.setattr(main.backend, "nc", None)
    monkeypatch.setattr(main.backend, "is_ready", False)
    monkeypatch.setattr(main.chat_bridge, "nc", None)
    monkeypatch.setattr(main.chat_bridge, "_started", False)
    yield TestClient(main.app)
    main.app.dependency_overrides.pop(main.require_lan_client, None)


def _bring_bridge_up(mesh=True, bridge=True):
    main.backend.nc = _FakeNats(connected=mesh)
    main.chat_bridge.nc = _FakeNats(connected=bridge)
    main.chat_bridge._started = True


def test_mesh_connection_false_is_not_ready_but_alive(client):
    ready = client.get("/ready")
    assert ready.status_code == 503
    assert ready.json()["not_ready"] == ["mesh", "chat_bridge"]
    # The process is alive throughout; only readiness reflects dependencies.
    assert client.get("/health").status_code == 200


def test_connection_alone_does_not_imply_the_bridge_is_usable(client):
    main.backend.nc = _FakeNats()
    main.chat_bridge.nc = _FakeNats()  # connected, never subscribed

    ready = client.get("/ready")

    assert ready.status_code == 503
    assert ready.json()["required"] == {"mesh": True, "chat_bridge": False}
    assert ready.json()["not_ready"] == ["chat_bridge"]


def test_bridge_becoming_ready_flips_readiness(client):
    assert client.get("/ready").status_code == 503

    _bring_bridge_up()

    ready = client.get("/ready")
    assert ready.status_code == 200
    assert ready.json() == {
        "ready": True,
        "required": {"mesh": True, "chat_bridge": True},
        "not_ready": [],
    }


def test_lost_and_recovered_broker(client):
    _bring_bridge_up()
    assert client.get("/ready").status_code == 200

    # Broker goes away: the clients stay objects but report disconnected.
    main.backend.nc.is_connected = False
    main.chat_bridge.nc.is_connected = False
    lost = client.get("/ready")
    assert lost.status_code == 503
    assert lost.json()["not_ready"] == ["mesh", "chat_bridge"]
    assert client.get("/health").status_code == 200

    # nats-py reconnects on its own; readiness follows the live state.
    main.backend.nc.is_connected = True
    main.chat_bridge.nc.is_connected = True
    assert client.get("/ready").status_code == 200


def test_optional_vision_absent_does_not_block_a_text_profile(client):
    # Nothing vision- or voice-related exists in this process; a text-only
    # stack is ready on mesh plus chat bridge alone.
    _bring_bridge_up()
    ready = client.get("/ready")
    assert ready.status_code == 200
    assert set(ready.json()["required"]) == {"mesh", "chat_bridge"}


def test_degraded_sqlite_fallback_is_reported_but_does_not_block(client, monkeypatch):
    _bring_bridge_up()
    monkeypatch.setattr(
        main, "_read_sqlite_fallback_sentinel", lambda: {"reason": "pg timeout"}
    )
    ready = client.get("/ready")
    assert ready.status_code == 200
    assert ready.json()["degraded"] == {"sqlite_fallback": "pg timeout"}


def test_attach_to_mesh_recovers_after_a_failed_boot(client, monkeypatch):
    attempts = {"mesh": 0, "bridge": 0}

    async def fake_connect_mesh():
        attempts["mesh"] += 1
        if attempts["mesh"] >= 2:
            main.backend.nc = _FakeNats()
        return main.backend.nc is not None

    async def fake_start():
        attempts["bridge"] += 1
        if attempts["bridge"] < 2:
            raise ConnectionRefusedError("broker not up yet")
        main.chat_bridge.nc = _FakeNats()
        main.chat_bridge._started = True

    monkeypatch.setattr(main.backend, "connect_mesh", fake_connect_mesh)
    monkeypatch.setattr(main.chat_bridge, "start", fake_start)

    asyncio.run(main.attach_to_mesh())  # broker down: must not raise
    assert client.get("/ready").status_code == 503

    asyncio.run(main.attach_to_mesh())  # broker up
    assert client.get("/ready").status_code == 200
    assert attempts == {"mesh": 2, "bridge": 2}

    # Once ready, a further attempt touches nothing.
    asyncio.run(main.attach_to_mesh())
    assert attempts == {"mesh": 2, "bridge": 2}


def test_attach_to_mesh_replaces_a_client_nats_closed_for_good(client, monkeypatch):
    # nats-py closes the client after its reconnect attempts run out, so a
    # broker down for longer leaves nc set but closed. Readiness must open a
    # new client once the broker is back, not wait for a process restart.
    _bring_bridge_up()
    main.backend.nc = _FakeNats(closed=True)
    assert client.get("/ready").status_code == 503

    async def fake_nats_connect(url, **kwargs):
        return _FakeNats()

    monkeypatch.setattr(main.nats, "connect", fake_nats_connect)
    asyncio.run(main.attach_to_mesh())
    assert not main.backend.nc.is_closed
    assert client.get("/ready").status_code == 200


def test_attach_to_mesh_leaves_a_reconnecting_client_alone(client, monkeypatch):
    # A client that is only reconnecting comes back by itself; opening a
    # second one would leak a connection.
    _bring_bridge_up()
    reconnecting = _FakeNats(connected=False)
    main.backend.nc = reconnecting
    calls = []

    async def fake_nats_connect(url, **kwargs):
        calls.append(url)
        return _FakeNats()

    monkeypatch.setattr(main.nats, "connect", fake_nats_connect)
    asyncio.run(main.attach_to_mesh())
    assert main.backend.nc is reconnecting
    assert calls == []


def test_failed_bridge_start_leaves_no_connection_behind(monkeypatch):
    bridge = ChatBridge()
    leaked = _FakeNats()

    async def fake_connect():
        bridge.nc = leaked

    async def failing_subscribe(*args, **kwargs):
        raise TimeoutError("subscribe timed out")

    monkeypatch.setattr(bridge, "connect", fake_connect)
    monkeypatch.setattr(bridge, "subscribe", failing_subscribe)

    with pytest.raises(TimeoutError):
        asyncio.run(bridge.start())

    assert leaked.closed
    assert bridge.nc is None
    assert not bridge._started
    assert not bridge.is_usable()
