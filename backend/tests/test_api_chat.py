"""`app/api/chat.py` (roadmap Phase 5.2) is the web UI's only text path onto
the real cognitive pipeline -- a WebSocket that publishes `chat.input` and
fans out `chat.output` to every connected browser tab from one shared
JetStream subscription.

Two things this suite exists to pin down:

1. The app-wide `require_lan_client`/`require_session_auth` dependencies were
   retyped from `Request` to `HTTPConnection` specifically so they would
   apply to this WebSocket route at all -- a `Request`-typed dependency
   raises `TypeError` on every WebSocket connection attempt rather than
   enforcing the policy, silently exempting the socket instead of gating it.
2. `ChatBridge` holds one durable JetStream consumer for the process, not one
   per connection (`BaseAgent.subscribe` has no ephemeral mode), so two
   connections attached to the same broadcast must each see every message,
   and a closed connection must not leak its queue in `_listeners` forever.
"""

import pytest
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketDenialResponse
from starlette.websockets import WebSocketDisconnect

import app.api.chat as chat_module
from app.api.chat import ChatBridge
from app.api.chat import bridge as chat_bridge
from app.contracts import ChatInput, ChatInputMetadata, ChatOutput, Topics
from main import app

WS_PATH = "/api/chat/ws"
AUTH_HEADERS = {"x-backend-key": "test-key"}


@pytest.fixture(autouse=True)
def _auth_env(monkeypatch):
    from app import config as config_module

    monkeypatch.setattr(config_module.config_instance, "LAN_ONLY", False)
    monkeypatch.setattr(config_module.config_instance, "BACKEND_ACCESS_KEY", "test-key")


@pytest.fixture(autouse=True)
def _reset_bridge():
    """The bridge is a process-wide singleton (one JetStream consumer for
    every browser tab) -- reset its per-test state so a queue attached or a
    connection opened in one test can't leak into the next."""
    chat_bridge._listeners.clear()
    # The route tests simulate a successfully started bridge; readiness has a
    # separate regression test below and real startup is covered by lifespan.
    chat_bridge._started = True
    chat_bridge.nc = None
    chat_bridge.js = None
    yield
    chat_bridge._listeners.clear()
    chat_bridge._started = True
    chat_bridge.nc = None
    chat_bridge.js = None


@pytest.fixture
def client():
    return TestClient(app)


def test_rejects_a_connection_with_no_key_configured_and_missing(client, monkeypatch):
    from app import config as config_module

    monkeypatch.setattr(config_module.config_instance, "BACKEND_ACCESS_KEY", None)
    with pytest.raises(WebSocketDenialResponse):
        with client.websocket_connect(WS_PATH):
            pass


def test_rejects_a_connection_with_the_wrong_key(client):
    with pytest.raises(WebSocketDenialResponse):
        with client.websocket_connect(WS_PATH, headers={"x-backend-key": "wrong"}):
            pass


def test_rejects_the_access_key_in_the_query_string(client):
    """ANI-12: the key must never travel in a URL."""
    with pytest.raises(WebSocketDenialResponse):
        with client.websocket_connect(f"{WS_PATH}?key=test-key"):
            pass


def test_ticket_mint_requires_the_key(client):
    assert client.post("/api/chat/ticket").status_code == 401


def test_browser_flow_connects_with_a_one_time_ticket(client):
    minted = client.post("/api/chat/ticket", headers=AUTH_HEADERS)
    assert minted.status_code == 200
    body = minted.json()
    assert body["ticket"] and body["expires_in"] > 0

    with client.websocket_connect(f"{WS_PATH}?ticket={body['ticket']}"):
        pass
    # Single use: the same ticket cannot open a second socket.
    with pytest.raises(WebSocketDenialResponse):
        with client.websocket_connect(f"{WS_PATH}?ticket={body['ticket']}"):
            pass


def test_rejects_an_unknown_ticket(client):
    with pytest.raises(WebSocketDenialResponse):
        with client.websocket_connect(f"{WS_PATH}?ticket=not-a-real-ticket"):
            pass


def test_accepts_a_connection_with_the_correct_key(client):
    with client.websocket_connect(WS_PATH, headers=AUTH_HEADERS):
        pass  # connecting and closing cleanly is the assertion


def test_sending_text_publishes_a_chat_input_with_a_turn_id(client):
    published = []

    async def _fake_publish(subject, data, **kwargs):
        published.append((subject, data))

    chat_bridge.publish = _fake_publish  # bypass BaseAgent/NATS entirely
    with client.websocket_connect(WS_PATH, headers=AUTH_HEADERS) as ws:
        ws.send_text("hello friend")
        import time

        time.sleep(0.05)  # let the server-side receive loop run

    assert len(published) == 1
    subject, data = published[0]
    assert subject.value == "chat.input"
    assert data["text"] == "hello friend"
    assert data["turn_id"]  # a real turn id was minted, not left blank
    assert data["metadata"]["source"] == "web_chat"


def test_blank_messages_are_not_published(client):
    published = []

    async def _fake_publish(subject, data, **kwargs):
        published.append((subject, data))

    chat_bridge.publish = _fake_publish
    with client.websocket_connect(WS_PATH, headers=AUTH_HEADERS) as ws:
        ws.send_text("   ")
        import time

        time.sleep(0.05)

    assert published == []


def test_a_chat_output_message_is_forwarded_to_the_connected_socket(client):
    with client.websocket_connect(WS_PATH, headers=AUTH_HEADERS) as ws:
        # Nothing calls the mesh here -- simulate what BaseAgent.subscribe's
        # handler would do on a real chat.output delivery.
        import asyncio

        asyncio.run(
            chat_bridge._on_chat_output(
                ChatOutput(content="hi there", turn_id="t1").model_dump()
            )
        )
        received = ws.receive_json()

    assert received["content"] == "hi there"
    assert received["turn_id"] == "t1"


def test_two_connections_both_receive_the_same_broadcast(client):
    import asyncio

    with client.websocket_connect(WS_PATH, headers=AUTH_HEADERS) as ws1:
        with client.websocket_connect(WS_PATH, headers=AUTH_HEADERS) as ws2:
            asyncio.run(
                chat_bridge._on_chat_output(
                    ChatOutput(content="broadcast", turn_id="t2").model_dump()
                )
            )
            assert ws1.receive_json()["content"] == "broadcast"
            assert ws2.receive_json()["content"] == "broadcast"


def test_closing_a_connection_detaches_its_listener_queue(client):
    assert len(chat_bridge._listeners) == 0
    with client.websocket_connect(WS_PATH, headers=AUTH_HEADERS):
        assert len(chat_bridge._listeners) == 1
    assert len(chat_bridge._listeners) == 0


def test_chat_rejects_connections_when_the_mesh_is_not_ready(client):
    chat_bridge._started = False
    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect(WS_PATH, headers=AUTH_HEADERS):
            pass
    assert exc_info.value.code == 1013


def test_chat_listener_queue_is_bounded_and_keeps_newest_output():
    queue = chat_bridge.attach()
    try:
        for index in range(chat_module.CHAT_LISTENER_QUEUE_SIZE + 1):
            import asyncio

            asyncio.run(
                chat_bridge._on_chat_output(
                    ChatOutput(content=str(index), turn_id=str(index)).model_dump()
                )
            )
        assert queue.qsize() == chat_module.CHAT_LISTENER_QUEUE_SIZE
        assert queue.get_nowait().turn_id == "1"
    finally:
        chat_bridge.detach(queue)


def test_spoken_chat_input_is_forwarded_as_user_message(client):
    import asyncio

    with client.websocket_connect(WS_PATH, headers=AUTH_HEADERS) as ws:
        asyncio.run(
            chat_bridge._on_chat_input(
                ChatInput(
                    text="spoken prompt",
                    turn_id="utt-7",
                    metadata=ChatInputMetadata(source="whisper"),
                ).model_dump()
            )
        )
        received = ws.receive_json()

    assert received["role"] == "user"
    assert received["content"] == "spoken prompt"
    assert received["turn_id"] == "utt-7"
    assert received["done"] is True


def test_chat_bridge_ignores_subconscious_web_chat_and_blank_inputs():
    import asyncio

    queue = chat_bridge.attach()
    try:
        for payload in (
            ChatInput(
                text="internal thought",
                turn_id="sub-1",
                metadata=ChatInputMetadata(source="subconscious"),
            ).model_dump(),
            ChatInput(
                text="typed locally",
                turn_id="web-1",
                metadata=ChatInputMetadata(source="web_chat"),
            ).model_dump(),
            ChatInput(
                text="   ",
                turn_id="blank-1",
                metadata=ChatInputMetadata(source="whisper"),
            ).model_dump(),
        ):
            asyncio.run(chat_bridge._on_chat_input(payload))
        assert queue.empty()
    finally:
        chat_bridge.detach(queue)


def test_chat_bridge_start_subscribes_to_chat_output_and_chat_input(monkeypatch):
    import asyncio

    bridge = ChatBridge()
    subscribed = []

    async def fake_connect():
        bridge.nc = object()

    async def fake_subscribe(subject, callback, **kwargs):
        subscribed.append((subject, kwargs.get("deliver_policy")))

    monkeypatch.setattr(bridge, "connect", fake_connect)
    monkeypatch.setattr(bridge, "subscribe", fake_subscribe)

    asyncio.run(bridge.start())
    assert subscribed == [
        (Topics.CHAT_OUTPUT, "new"),
        (Topics.CHAT_INPUT, "new"),
    ]


def test_on_chat_output_skips_validation_when_no_listeners(monkeypatch):
    import asyncio

    calls = 0
    real_validate = ChatOutput.model_validate

    def counting_validate(cls, *args, **kwargs):
        nonlocal calls
        calls += 1
        return real_validate(*args, **kwargs)

    monkeypatch.setattr(ChatOutput, "model_validate", classmethod(counting_validate))
    asyncio.run(chat_bridge._on_chat_output({"content": "hi", "turn_id": "t0"}))
    assert calls == 0


def test_forward_serializes_directly_without_model_dump_dict(client, monkeypatch):
    import asyncio

    dump_calls = 0
    real_dump = ChatOutput.model_dump

    def counting_dump(self, *args, **kwargs):
        nonlocal dump_calls
        dump_calls += 1
        return real_dump(self, *args, **kwargs)

    with client.websocket_connect(WS_PATH, headers=AUTH_HEADERS) as ws:
        payload = ChatOutput(content="direct json", turn_id="t9").model_dump()
        monkeypatch.setattr(ChatOutput, "model_dump", counting_dump)
        asyncio.run(chat_bridge._on_chat_output(payload))
        received = ws.receive_json()

    assert received["content"] == "direct json"
    assert received["turn_id"] == "t9"
    assert dump_calls == 0
