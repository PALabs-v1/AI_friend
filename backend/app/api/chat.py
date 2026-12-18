"""Live text chat + transcript, over the real mesh (roadmap Phase 5.2).

The web UI's only text path onto the cognitive pipeline -- publishes
`chat.input` and streams `chat.output` back, exactly like
`scripts/talk.py`'s REPL, just fanned out over a WebSocket instead of a
terminal loop.

One shared subscription for the process, not one per browser tab:
`BaseAgent.subscribe` always creates a *durable* JetStream consumer (there is
no ephemeral option -- see `BaseAgent.subscribe`'s docstring), so opening a
fresh durable per WebSocket connection would leak one consumer per tab-open
or reconnect, forever. `ChatBridge` holds the single subscription for the
app's lifetime (started/stopped from `main.py`'s lifespan) and fans each
`chat.output` message out to every currently-connected socket in-process via
a per-connection queue instead.

Auth is intentionally not handled here: this router is mounted in `main.py`
alongside the other Phase 5.1 routers, under the same
`dependencies=[Depends(require_session_auth)]` -- `require_session_auth` (and
the app-wide `require_lan_client`) are typed on `HTTPConnection`, the common
base of `Request` and `WebSocket`, specifically so the one auth mechanism
covers this socket too rather than needing a second one invented here.
"""

import asyncio
import logging
import time
import uuid
from typing import Literal

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

from ..agents.base import BaseAgent
from ..contracts import ChatInput, ChatInputMetadata, ChatOutput, Topics
from ..rate_limit import FixedWindowRateLimiter
from ..session_tickets import websocket_tickets

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/chat", tags=["chat"])
CHAT_LISTENER_QUEUE_SIZE = 128
# One typed message is one model turn. Both caps are far above what a person
# types; keyed by client address, so reconnecting does not reset them.
MAX_CHAT_CHARS = 8_000
chat_limiter = FixedWindowRateLimiter(max_requests=20, window_seconds=10.0)


class ChatUserMessage(BaseModel):
    """Spoken/external user prompt forwarded to connected web chat clients."""

    role: Literal["user"] = "user"
    content: str
    turn_id: str | None = None
    source: str | None = None
    done: bool = True
    timestamp: float = Field(default_factory=time.time)


class ChatBridge(BaseAgent):
    """Singleton mesh connection for the web chat surface."""

    def __init__(self):
        super().__init__(name="web_chat_bridge")
        self._listeners: set[asyncio.Queue] = set()
        self._started = False

    async def start(self) -> None:
        if self._started:
            return
        try:
            await self.connect()
            await self.subscribe(
                Topics.CHAT_OUTPUT, self._on_chat_output, deliver_policy="new"
            )
            await self.subscribe(
                Topics.CHAT_INPUT, self._on_chat_input, deliver_policy="new"
            )
        except Exception:
            # The signaling process retries this until the mesh is reachable
            # (main.py's readiness loop), so a half-finished attempt must not
            # leave an open connection behind for the next one to orphan.
            await self._discard_connection()
            raise
        self._started = True

    async def _discard_connection(self) -> None:
        nc, self.nc, self.js = self.nc, None, None
        if nc is None:
            return
        try:
            await nc.close()
        except Exception:
            logger.debug(
                "chat bridge: closing a failed connection raised", exc_info=True
            )

    def is_usable(self) -> bool:
        """Subscribed to chat output *and* currently connected to the broker.

        A started bridge whose broker went away is not usable until the
        client reconnects, so readiness reads the live connection state rather
        than trusting ``_started`` alone.
        """
        return self._started and bool(getattr(self.nc, "is_connected", False))

    def _enqueue(self, item: ChatOutput | ChatUserMessage) -> None:
        for queue in list(self._listeners):
            if queue.full():
                # A browser tab that stops reading must not grow this
                # process's heap forever. Keep the newest output, which is
                # more useful for a reconnecting transcript than stale chunks.
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            queue.put_nowait(item)

    async def _on_chat_output(self, data: dict) -> None:
        if not self._listeners:
            return
        self._enqueue(ChatOutput.model_validate(data))

    async def _on_chat_input(self, data: dict) -> None:
        msg = ChatInput.model_validate(data)
        source = msg.metadata.source if msg.metadata else None
        if source in ("subconscious", "web_chat") or not msg.text.strip():
            return
        self._enqueue(
            ChatUserMessage(
                content=msg.text,
                turn_id=msg.turn_id or msg.utterance_id,
                source=source,
            )
        )

    def attach(self) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=CHAT_LISTENER_QUEUE_SIZE)
        self._listeners.add(queue)
        return queue

    def detach(self, queue: asyncio.Queue) -> None:
        self._listeners.discard(queue)

    async def send(self, text: str) -> str:
        turn_id = str(uuid.uuid4())
        await self.publish(
            Topics.CHAT_INPUT,
            ChatInput(
                text=text,
                turn_id=turn_id,
                metadata=ChatInputMetadata(source="web_chat"),
            ).model_dump(),
        )
        return turn_id

    async def stop(self) -> None:
        self._started = False
        await super().stop()


bridge = ChatBridge()


@router.post("/ticket")
async def mint_chat_ticket() -> dict:
    """One-time ticket for opening `/api/chat/ws` from a browser (ANI-12).

    A browser cannot put `x-backend-key` on a WebSocket handshake, so the web
    UI asks the Next.js server for a ticket (the Next.js server holds the key
    and calls this route with the header), then connects with `?ticket=`.
    The router-level `require_session_auth` only honours tickets on
    WebSocket connections, so a ticket can never mint another ticket.
    """
    return {
        "ticket": websocket_tickets.mint(),
        "expires_in": websocket_tickets.ttl_seconds,
    }


@router.websocket("/ws")
async def chat_websocket(websocket: WebSocket) -> None:
    if not bridge._started:
        await websocket.close(code=1013, reason="Chat mesh is not ready")
        return
    await websocket.accept()
    queue = bridge.attach()
    forward_task = asyncio.create_task(_forward(websocket, queue))
    try:
        while True:
            text = (await websocket.receive_text()).strip()
            if not text:
                continue
            if len(text) > MAX_CHAT_CHARS:
                await websocket.close(code=1009, reason="Message too long")
                break
            host = websocket.client.host if websocket.client else "unknown"
            if not chat_limiter.allow(host):
                await websocket.close(code=1008, reason="Too many messages")
                break
            await bridge.send(text)
    except WebSocketDisconnect:
        pass
    finally:
        bridge.detach(queue)
        forward_task.cancel()
        try:
            await forward_task
        except asyncio.CancelledError:
            pass


async def _forward(websocket: WebSocket, queue: asyncio.Queue) -> None:
    while True:
        output = await queue.get()
        await websocket.send_text(output.model_dump_json())
