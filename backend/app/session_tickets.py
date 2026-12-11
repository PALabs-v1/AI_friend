"""One-time WebSocket tickets, so the backend access key never rides in a URL.

Browsers cannot set custom headers on a WebSocket handshake, which is why the
web chat used to put `BACKEND_ACCESS_KEY` in `?key=` -- and why that key then
landed in proxy logs, browser history and the JS bundle (`NEXT_PUBLIC_*`).

The browser now asks the Next.js server (which holds the key server-side) to
call `POST /api/chat/ticket`; the backend mints a random ticket that:

- is single use: `consume()` deletes it on the first attempt, valid or not;
- expires after `ttl_seconds` (30 s by default), well under any log rotation;
- is unrelated to the key, so a ticket that does leak grants nothing later.

The store is in-process on purpose. The signaling service runs one uvicorn
worker (`python main.py`), and the ticket is minted and redeemed by that same
process within seconds. A multi-worker deployment would need a shared store;
`max_outstanding` keeps a misbehaving caller from growing this dict forever.
"""

from __future__ import annotations

import secrets
import threading
import time
from collections.abc import Callable


class TicketStore:
    def __init__(
        self,
        ttl_seconds: float = 30.0,
        max_outstanding: int = 256,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._ttl = ttl_seconds
        self._max = max_outstanding
        self._clock = clock
        self._tickets: dict[str, float] = {}
        self._lock = threading.Lock()

    @property
    def ttl_seconds(self) -> float:
        return self._ttl

    def _prune(self, now: float) -> None:
        expired = [t for t, exp in self._tickets.items() if exp <= now]
        for ticket in expired:
            del self._tickets[ticket]

    def mint(self) -> str:
        with self._lock:
            now = self._clock()
            self._prune(now)
            while len(self._tickets) >= self._max:
                # Drop the ticket closest to expiry. A caller that mints
                # faster than it connects loses its own oldest tickets, not
                # anyone else's ability to mint.
                oldest = min(self._tickets, key=self._tickets.__getitem__)
                del self._tickets[oldest]
            ticket = secrets.token_urlsafe(32)
            self._tickets[ticket] = now + self._ttl
            return ticket

    def consume(self, ticket: str | None) -> bool:
        if not ticket:
            return False
        with self._lock:
            expiry = self._tickets.pop(ticket, None)
            if expiry is None:
                return False
            return expiry > self._clock()

    def __len__(self) -> int:
        with self._lock:
            return len(self._tickets)


websocket_tickets = TicketStore()
