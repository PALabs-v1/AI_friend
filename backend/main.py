import asyncio
import json
import logging
import os
import re
import secrets
from contextlib import asynccontextmanager, suppress

import nats
import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from livekit import api
from starlette.requests import HTTPConnection

from app.api.chat import bridge as chat_bridge
from app.api.chat import router as chat_router
from app.api.friend_data import router as friend_data_router
from app.api.memory import router as memory_router
from app.api.persona import router as persona_router
from app.api.voice import router as voice_router
from app.config import Config
from app.logging_config import setup_logging
from app.nats_inbox import inbox_prefix
from app.network import is_lan_client_allowed, is_loopback_client
from app.rate_limit import FixedWindowRateLimiter
from app.session_tickets import websocket_tickets

# scripts.bootstrap, not scripts: the old import pointed at a module that does not
# exist, so main.py could not even be imported — the Provisioning Guard below,
# together with its "models verified and locked" log, had never once run.
from scripts.bootstrap.provision_models import ensure_models_provisioned

# Configure logging
setup_logging(level=logging.INFO, json_format=getattr(Config, "LOG_JSON", False))
logger = logging.getLogger("ai_friend_backend")


class AIBackend:
    """
    Sovereign signaling server for the AI Friend Voice Mesh.
    Manages WebRTC tokens and broadcasts control signals via NATS.
    """

    def __init__(self):
        self.vision_source = "screen"  # screen | camera
        self.is_ready = False
        self.nc = None

    async def initialize(self):
        """Minimal initialization for signaling server with Provisioning Guard."""
        logger.info("Initializing AI Friend Signaling Backend...")
        if Config.ENVIRONMENT == "production":
            # #162/#309: a signaling server missing one of these answers every
            # request with an error while its health check stays green.
            required = ["LIVEKIT_API_KEY", "LIVEKIT_API_SECRET"]
            if not Config.TRUST_LOOPBACK_CLIENTS:
                required.append("BACKEND_ACCESS_KEY")
            missing = [name for name in required if not getattr(Config, name)]
            if missing:
                raise RuntimeError(
                    f"ENVIRONMENT=production needs {', '.join(missing)}. Run "
                    "start.sh or start.ps1, or set them in .env."
                )

        # 1. Provisioning Guard (Local Model Verification)
        try:
            # Downloads and hashes hundreds of MB: not on the event loop.
            await asyncio.to_thread(ensure_models_provisioned)
            logger.info("✅ Core models verified and locked.")
        except Exception as e:
            logger.error(f"❌ Provisioning Guard Failure: {e}")
            # In a production identity system, we might halt boot here.

        # 2. Network Mesh Discovery
        await self.connect_mesh()

        logger.info("Signaling server ready.")

    async def connect_mesh(self) -> bool:
        """Open the signaling NATS connection; return whether it is up.

        Never raises: a failed attempt leaves ``nc`` unset so the readiness
        loop in ``lifespan`` can try again instead of the process staying
        unready until someone restarts it.
        """
        if self.mesh_connected():
            return True
        if not self.mesh_needs_connection():
            # Still reconnecting on its own; a second client would leak.
            return False
        try:
            connect_kwargs = {}
            nats_user = os.getenv("NATS_USER")
            nats_password = os.getenv("NATS_PASSWORD")
            if nats_user and nats_password:
                connect_kwargs.update(
                    user=nats_user,
                    password=nats_password,
                    inbox_prefix=inbox_prefix(nats_user),
                )
            self.nc = await nats.connect(Config.NATS_URL, **connect_kwargs)
            logger.info(f"Connected to NATS at {Config.NATS_URL}")
            self.is_ready = True
        except Exception as e:
            logger.error(f"Failed to connect to NATS: {e}")
            # We don't crash here, but is_ready will stay False
        return self.is_ready

    def mesh_connected(self) -> bool:
        """Live broker state, not the boot-time flag: a lost broker reads False."""
        return bool(getattr(self.nc, "is_connected", False))

    def mesh_needs_connection(self) -> bool:
        """No client, or one nats-py has closed for good.

        nats.connect gives up after its default 60 reconnect attempts and
        closes the client, so a broker that stays down longer leaves ``nc``
        set but closed. That client never comes back by itself; a client
        that is merely reconnecting does, and must not be replaced.
        """
        return self.nc is None or bool(getattr(self.nc, "is_closed", False))

    async def get_livekit_token(self, participant_name: str):
        """Generate a token for a user to join the mesh room."""
        token = (
            api.AccessToken(Config.LIVEKIT_API_KEY, Config.LIVEKIT_API_SECRET)
            .with_identity(participant_name)
            .with_name(participant_name)
            .with_grants(api.VideoGrants(room_join=True, room="ai-friend-room"))
        )
        return token.to_jwt()

    async def toggle_vision_source(self, source: str):
        """Broadcast vision source change to the mesh."""
        self.vision_source = source
        if self.nc:
            js = self.nc.jetstream()
            payload = {"action": "switch_source", "source": source}
            await js.publish("vision.control", json.dumps(payload).encode())
            logger.info(f"Broadcasted vision switch: {source}")
        else:
            logger.warning("NATS not connected, cannot broadcast vision switch")
        return {"status": "ok", "source": source}

    async def cleanup(self):
        """Close connections."""
        if self.nc:
            await self.nc.close()
            logger.info("NATS connection closed.")


backend = AIBackend()


async def require_lan_client(conn: HTTPConnection):
    """Typed on `HTTPConnection`, the common base of `Request` and
    `WebSocket`, not `Request` -- this is an app-wide dependency (applied to
    every route, `app = FastAPI(dependencies=[Depends(require_lan_client)])`
    below), and FastAPI resolves a `Request`-typed parameter against an HTTP
    scope only. A WebSocket route reaching this with the narrower type raises
    a plain `TypeError` on every connection attempt, not a 403 -- silently
    exempting sockets from the LAN policy rather than enforcing it. `Request`
    and `WebSocket` both carry `.client`, so the narrower type bought nothing.
    """
    if not Config.LAN_ONLY:
        return

    # In a local-only system, x-forwarded-for should not be trusted as it can be spoofed.
    # We strictly check the direct client host connection.
    host = conn.client.host if conn.client else None
    if not is_lan_client_allowed(host):
        raise HTTPException(status_code=403, detail="LAN clients only")


async def require_session_auth(conn: HTTPConnection):
    """Gate the signaling API behind BACKEND_ACCESS_KEY (C1, ANI-12, #309).

    require_lan_client only restricts *where* a caller can connect from - with
    LAN_ONLY on, that's still "any device on the WiFi," and with it off, no
    network check applies at all. Without this, anyone who can reach the port
    can mint a room-join token, read the friend's memory or import over it.

    How the key may arrive:

    - HTTP: only the `x-backend-key` header. The old `?key=` query fallback is
      gone; a key in a URL ends up in proxy access logs and browser history.
      The web UI never holds the key now: it calls the Next.js route handler
      at `frontend/app/api/backend/[...path]/route.js`, which adds the header
      server-side.
    - WebSocket: the header (non-browser clients), or a one-time `?ticket=`
      from `POST /api/chat/ticket`, because a browser cannot set headers on a
      WebSocket handshake. See `app/session_tickets.py`.

    The same-machine bypass is opt-in via TRUST_LOOPBACK_CLIENTS. It used to be
    unconditional, which turned any reverse proxy on the host into an open
    door, since every proxied request arrives from 127.0.0.1.

    Typed on `HTTPConnection` (see `require_lan_client`) so this same
    dependency also gates `/api/chat/ws` -- the chat transcript is as
    sensitive as a room-join token, not less.
    """
    host = conn.client.host if conn.client else None
    if Config.TRUST_LOOPBACK_CLIENTS and is_loopback_client(host):
        return

    if conn.scope.get("type") == "websocket":
        ticket = conn.query_params.get("ticket")
        if ticket is not None:
            if websocket_tickets.consume(ticket):
                return
            raise HTTPException(status_code=401, detail="Invalid or expired ticket")

    expected = Config.BACKEND_ACCESS_KEY
    if not expected:
        raise HTTPException(
            status_code=503,
            detail="BACKEND_ACCESS_KEY must be set to serve this request",
        )

    provided = conn.headers.get("x-backend-key")
    if not provided or not secrets.compare_digest(provided, expected):
        raise HTTPException(status_code=401, detail="Invalid or missing session key")


# LiveKit identities are visible to every participant in the room, and
# `transport-agent` is the backend's own publisher (transport_agent.py). A
# caller must not be able to join as it, or as any other mesh service.
_PARTICIPANT_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_RESERVED_PARTICIPANT_SUFFIXES = ("-agent",)


def validate_participant(participant: str) -> str:
    if not _PARTICIPANT_RE.fullmatch(participant or ""):
        raise HTTPException(
            status_code=422,
            detail="participant must be 1-64 letters, digits, '-' or '_'",
        )
    if participant.lower().endswith(_RESERVED_PARTICIPANT_SUFFIXES):
        raise HTTPException(
            status_code=422, detail="participant name is reserved for the mesh"
        )
    return participant


_token_rate_limiter = FixedWindowRateLimiter(
    max_requests=Config.TOKEN_RATE_LIMIT_MAX_REQUESTS,
    window_seconds=Config.TOKEN_RATE_LIMIT_WINDOW_SECONDS,
)


async def require_token_rate_limit(request: Request):
    """Cap session-token minting per client IP (H3).

    Applies regardless of auth outcome/loopback status: a valid
    BACKEND_ACCESS_KEY, or being the trusted loopback host, says who may call
    /token, not how often. Unthrottled, either can still flood LiveKit
    session capacity and this process's own resources.
    """
    host = request.client.host if request.client else "unknown"
    if not _token_rate_limiter.allow(host):
        raise HTTPException(status_code=429, detail="Too many token requests")


# How often an unready process tries the mesh again. Bounded and finite per
# attempt (nats.connect has its own connect timeout), so a broker that comes up
# after the backend turns /ready green without a restart.
READINESS_RETRY_SECONDS = 5.0


async def attach_to_mesh() -> None:
    """One attempt to bring every required dependency up. Never raises."""
    if backend.mesh_needs_connection():
        await backend.connect_mesh()
    if not chat_bridge._started:
        try:
            await chat_bridge.start()
        except Exception:
            # Same tolerance as backend.initialize(): a NATS hiccup at boot
            # degrades live chat, it does not stop the process from serving
            # every other route.
            logger.exception(
                "chat bridge: failed to attach to the mesh; /api/chat/ws will "
                "be unavailable until NATS is reachable"
            )


async def _keep_attaching(interval: float = READINESS_RETRY_SECONDS) -> None:
    while True:
        await asyncio.sleep(interval)
        if backend.mesh_needs_connection() or not chat_bridge._started:
            await attach_to_mesh()


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    await backend.initialize()
    await attach_to_mesh()
    retry_task = asyncio.create_task(_keep_attaching())
    yield
    # Shutdown
    retry_task.cancel()
    with suppress(asyncio.CancelledError):
        await retry_task
    await chat_bridge.stop()
    await backend.cleanup()


app = FastAPI(
    title="AI Friend Cognitive Runtime",
    description="Signaling and Control Hub for AI Friend Multi-Agent Voice System",
    lifespan=lifespan,
    dependencies=[Depends(require_lan_client)],
)

# CORS Middleware (Local Access)
#
# Credentials must never be combined with a wildcard origin. The CORS spec forbids
# it, and Starlette reacts by reflecting back whichever Origin the caller sent —
# which would let any website on the internet make credentialed requests against
# this host. Resolve the origin policy explicitly rather than always passing
# allow_credentials=True.
_lan_default = Config.LAN_ONLY and Config.ALLOWED_ORIGINS == ["*"]

if _lan_default:
    # Local-first default: permit loopback / private-range origins via regex.
    _cors_policy = {
        "allow_origins": [],
        "allow_origin_regex": Config.LAN_CORS_ORIGIN_REGEX,
        "allow_credentials": True,
    }
elif "*" in Config.ALLOWED_ORIGINS:
    logger.warning(
        "ALLOWED_ORIGINS is '*' while LAN_ONLY is disabled. Disabling credentialed "
        "CORS, since wildcard-plus-credentials would reflect arbitrary origins. "
        "Set an explicit origin allowlist to re-enable credentials."
    )
    _cors_policy = {
        "allow_origins": ["*"],
        "allow_origin_regex": None,
        "allow_credentials": False,
    }
else:
    _cors_policy = {
        "allow_origins": Config.ALLOWED_ORIGINS,
        "allow_origin_regex": None,
        "allow_credentials": True,
    }

app.add_middleware(
    CORSMiddleware,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
    **_cors_policy,
)

# Phase 5.1: the onboarding/admin HTTP surface (persona compile/commit, voice
# enrollment, memory browse, export/import). Session-authed like /token, and
# for a stronger reason -- these read and write the friend's actual identity
# and memory, not just mint a room-join token.
for _router in (
    persona_router,
    memory_router,
    voice_router,
    friend_data_router,
    chat_router,
):
    app.include_router(_router, dependencies=[Depends(require_session_auth)])


# #155: HSTS tells a browser to upgrade this origin to HTTPS on every future
# visit, but is only safe to promise once TLS is actually terminated in front
# of this process — gated on ENVIRONMENT=production (the same signal #162
# added) rather than always-on, so local/LAN HTTP development is untouched.
# TLS termination itself (the reverse proxy / load balancer that decides
# whether port 443 exists at all) is deployment-specific infra, not something
# this process can configure for itself, and stays out of scope here.
if Config.ENVIRONMENT == "production":

    @app.middleware("http")
    async def add_hsts_header(request: Request, call_next):
        response = await call_next(request)
        response.headers["Strict-Transport-Security"] = (
            "max-age=31536000; includeSubDomains"
        )
        return response


@app.get("/")
async def root():
    return {
        "status": "online",
        "identity": "AI Friend Gateway",
        "ready": backend.is_ready,
    }


@app.get("/status")
async def get_status():
    """Health check endpoint for Docker/K8s"""
    return {"status": "ok", "ready": backend.is_ready}


@app.get(
    "/token",
    dependencies=[
        Depends(require_session_auth),
        Depends(require_token_rate_limit),
    ],
)
async def get_token(participant: str = "user"):
    """LiveKit Token Endpoint"""
    validate_participant(participant)
    try:
        token = await backend.get_livekit_token(participant)
        return {"token": token, "url": Config.LIVEKIT_PUBLIC_URL}
    except Exception as e:
        logger.error(f"Token generation failed: {e}")
        raise HTTPException(status_code=500, detail="Token generation failed")


@app.post(
    "/start-session",
    dependencies=[
        Depends(require_session_auth),
        Depends(require_token_rate_limit),
    ],
)
async def start_session(participant: str = "user"):
    """Alias for token generation to support legacy frontend calls."""
    validate_participant(participant)
    try:
        token = await backend.get_livekit_token(participant)
        return {
            "token": token,
            "url": Config.LIVEKIT_PUBLIC_URL,
            "status": "session_started",
        }
    except Exception as e:
        logger.error(f"Session start failed: {e}")
        raise HTTPException(status_code=500, detail="Session start failed")


@app.post("/vision/toggle", dependencies=[Depends(require_session_auth)])
async def toggle_vision(source: str):
    """Vision Control Endpoint.

    Session-authed like `/token`, and for a stronger reason. `require_lan_client`
    only restricts *where* a caller connects from, which with LAN_ONLY on still
    means any device on the WiFi; this endpoint points a camera at the user. A
    guest on the same network being able to switch the vision source from
    `screen` to `camera` is a privacy boundary, not a preference.
    """
    if source not in ["screen", "camera"]:
        raise HTTPException(status_code=400, detail="Invalid vision source")
    return await backend.toggle_vision_source(source)


def _read_sqlite_fallback_sentinel() -> dict | None:
    """P1-6: runtime_bootstrap.py runs in a different process (brain_agent
    or the standalone bootstrap script), so a sentinel file is how it tells
    this process's /health that the emergency-only SQLite mode is active."""
    path = getattr(Config, "SQLITE_FALLBACK_HEALTH_FILE", "")
    if not path:
        return None
    try:
        with open(path) as fh:
            return json.loads(fh.read())
    except (OSError, ValueError):
        return None


@app.get("/health")
async def health():
    """Liveness: the process answers. Always 200; flags are diagnostics only.

    Compose waits on /ready, not here, because this stays green while the
    chat path is down (see readiness_report).
    """
    payload = {"status": "healthy", "nats": backend.is_ready}
    sqlite_fallback = _read_sqlite_fallback_sentinel()
    if sqlite_fallback:
        payload["degraded"] = True
        payload["degraded_reason"] = sqlite_fallback.get("reason")
    return payload


def readiness_report() -> dict:
    """What the text chat path needs, read from in-memory state only.

    No network call is made here, so the probe answers in bounded time even
    while the broker is unreachable. ``required`` decides the HTTP status;
    ``degraded`` is reported but never blocks. Optional voice and vision
    agents are separate containers with their own healthchecks and are not
    checked, so a text-only profile is ready without them.
    """
    required = {
        # The signaling connection (vision switch, control broadcasts).
        "mesh": backend.mesh_connected(),
        # Subscribed to chat output *and* connected: a connection alone is
        # not enough for /api/chat/ws to work.
        "chat_bridge": chat_bridge.is_usable(),
    }
    report = {
        "ready": all(required.values()),
        "required": required,
        "not_ready": [name for name, ok in required.items() if not ok],
    }
    sqlite_fallback = _read_sqlite_fallback_sentinel()
    if sqlite_fallback:
        report["degraded"] = {"sqlite_fallback": sqlite_fallback.get("reason")}
    return report


@app.get("/ready")
async def ready():
    report = readiness_report()
    return JSONResponse(report, status_code=200 if report["ready"] else 503)


if __name__ == "__main__":
    uvicorn.run(app, host=Config.BACKEND_BIND_HOST, port=8000)
