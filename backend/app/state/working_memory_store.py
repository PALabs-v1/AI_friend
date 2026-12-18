import asyncio
import json
import logging
import os
import sqlite3
import threading
from collections.abc import Awaitable
from typing import Any, cast

import redis
import redis.asyncio as aioredis

logger = logging.getLogger("working_memory_store")


class WorkingMemoryStore:
    """
    Tier-1 Working Memory Store.
    Uses Redis (127.0.0.1:6379) via `redis.asyncio` for distributed state sync
    and under-10ms latency, with an automatic local SQLite fallback
    (`working_memory.db`) executed off the event loop if Redis is offline.
    """

    def __init__(
        self,
        redis_host: str | None = None,
        redis_port: int | None = None,
        db_path: str = "working_memory.db",
        max_turns: int = 8,
    ):
        from .runtime_paths import redis_endpoint

        # Same parser as StateService (F-016); an empty REDIS_URL disables
        # Redis here too. Explicit arguments still win.
        endpoint = (
            (redis_host or "127.0.0.1", redis_port or 6379)
            if redis_host or redis_port
            else redis_endpoint()
        )

        self.max_turns = max_turns
        self.db_path = db_path
        self.redis_client: aioredis.Redis | None = None
        self._redis_endpoint: tuple[str, int] | None = None
        self._initial_redis_client: aioredis.Redis | None = None
        self._initial_loop: asyncio.AbstractEventLoop | None = None
        self._loop_clients: dict[asyncio.AbstractEventLoop, aioredis.Redis] = {}
        self._loop_clients_lock = threading.Lock()
        # L2: one connection reused for the lifetime of the store rather than
        # opening/closing a fresh handle on every fallback call; guarded by a
        # lock since each call arrives on a different asyncio.to_thread
        # worker thread and SQLite doesn't support concurrent writers anyway.
        self._sqlite_conn: sqlite3.Connection | None = None
        self._sqlite_lock = threading.Lock()

        # 1. Attempt Redis Connection via a short-lived synchronous ping so
        # construction stays synchronous (and safe both inside and outside an
        # active event loop) while deciding `redis_client is None` immediately.
        if endpoint is not None:
            probe: redis.Redis | None = None
            try:
                probe = redis.Redis(
                    host=endpoint[0],
                    port=endpoint[1],
                    db=0,
                    socket_connect_timeout=1.0,
                    decode_responses=True,
                )
                probe.ping()
                self._redis_endpoint = endpoint
                self._initial_redis_client = self._build_async_redis_client(endpoint)
                self.redis_client = self._initial_redis_client
                logger.info(
                    f"Connected to Redis Working Memory on {endpoint[0]}:{endpoint[1]}"
                )
            except Exception as e:
                self.redis_client = None
                logger.warning(
                    f"Redis Working Memory unavailable: {e}. Falling back to SQLite: {db_path}"
                )
            finally:
                if probe is not None:
                    try:
                        probe.close()
                    except Exception as close_err:
                        logger.debug(
                            "Redis Working Memory probe close warning: %s", close_err
                        )

        # 2. Setup SQLite fallback DB structure when Redis is unavailable at init.
        self._initialize_sqlite()

    @staticmethod
    def _build_async_redis_client(endpoint: tuple[str, int]) -> aioredis.Redis:
        return aioredis.Redis(
            host=endpoint[0],
            port=endpoint[1],
            db=0,
            socket_connect_timeout=1.0,
            decode_responses=True,
        )

    def _get_redis_client(self) -> aioredis.Redis | None:
        """Return an asyncio Redis client safe for the currently running loop."""
        client = self.redis_client
        if client is None:
            return None
        # Respect test-injected or manually replaced clients verbatim.
        if client is not self._initial_redis_client or self._redis_endpoint is None:
            return client

        loop = asyncio.get_running_loop()
        with self._loop_clients_lock:
            existing = self._loop_clients.get(loop)
            if existing is not None:
                return existing

            for closed_loop in [lp for lp in self._loop_clients if lp.is_closed()]:
                self._loop_clients.pop(closed_loop, None)

            if self._initial_loop is None:
                self._initial_loop = loop
                self._loop_clients[loop] = client
                return client

            # Never share a redis.asyncio pool/transport across distinct loops.
            loop_client = self._build_async_redis_client(self._redis_endpoint)
            self._loop_clients[loop] = loop_client
            return loop_client

    def _get_sqlite_connection(self) -> sqlite3.Connection:
        """Lazily create and cache the fallback connection (L2).

        `check_same_thread=False` is required because callers reach this from
        whichever `asyncio.to_thread` worker thread happens to run a given
        call; `self._sqlite_lock` (held by every call site) is what actually
        makes sharing the connection across threads safe.
        """
        if self._sqlite_conn is None:
            if self.db_path != ":memory:":
                db_dir = os.path.dirname(os.path.abspath(self.db_path))
                os.makedirs(db_dir, exist_ok=True)
            conn = sqlite3.connect(self.db_path, check_same_thread=False)
            try:
                conn.row_factory = sqlite3.Row
                self._ensure_sqlite_schema(conn)
            except Exception:
                conn.close()
                raise
            self._sqlite_conn = conn
        return self._sqlite_conn

    @staticmethod
    def _ensure_sqlite_schema(conn: sqlite3.Connection) -> None:
        cursor = conn.cursor()
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS working_turns (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                metadata TEXT DEFAULT '{}',
                timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS working_state (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
        """)
        conn.commit()

    def _initialize_sqlite(self) -> None:
        if self.redis_client is not None:
            return

        with self._sqlite_lock:
            self._get_sqlite_connection()

    def _close_sqlite(self) -> None:
        with self._sqlite_lock:
            if self._sqlite_conn is not None:
                self._sqlite_conn.close()
                self._sqlite_conn = None

    def _pop_clients_for_current_loop(
        self, loop: asyncio.AbstractEventLoop | None
    ) -> list[aioredis.Redis]:
        clients: list[aioredis.Redis] = []
        with self._loop_clients_lock:
            if loop is not None:
                loop_client = self._loop_clients.pop(loop, None)
                if loop_client is not None:
                    clients.append(loop_client)
            if (
                self._initial_redis_client is not None
                and self._initial_loop is None
                and self._initial_redis_client not in clients
            ):
                clients.append(self._initial_redis_client)
            if (
                self.redis_client is not None
                and self.redis_client is not self._initial_redis_client
                and self.redis_client not in clients
            ):
                clients.append(self.redis_client)

            for closed_loop in [lp for lp in self._loop_clients if lp.is_closed()]:
                self._loop_clients.pop(closed_loop, None)

            if not self._loop_clients:
                self._initial_redis_client = None
                self._initial_loop = None
                self.redis_client = None
        return clients

    async def close(self) -> None:
        """Close the current loop's asyncio Redis client and any SQLite fallback handle."""
        try:
            loop: asyncio.AbstractEventLoop | None = asyncio.get_running_loop()
        except RuntimeError:
            loop = None

        for client in self._pop_clients_for_current_loop(loop):
            try:
                aclose = getattr(client, "aclose", None)
                if callable(aclose):
                    await cast(Awaitable[Any], aclose())
            except Exception as e:
                logger.warning(f"Redis Working Memory close warning: {e}")

        if self._sqlite_conn is not None:
            await asyncio.to_thread(self._close_sqlite)

    # --- Real-Time Turns Playout (Last 5–8 turns) ---
    #
    # Redis operations run natively on the event loop via `redis.asyncio`;
    # only the blocking `sqlite3` fallback is off-loaded via `asyncio.to_thread`.

    async def add_turn(
        self, role: str, content: str, metadata: dict[str, Any] | None = None
    ) -> None:
        """Append a dialogue turn, immediately trimming excess turns to prevent context bloat."""
        meta_json = json.dumps(metadata or {})
        turn_data = {"role": role, "content": content, "metadata": meta_json}

        client = self._get_redis_client()
        if client is not None:
            try:
                # Add to Redis List and trim to max_turns
                await cast(
                    Awaitable[Any], client.rpush("working:turns", json.dumps(turn_data))
                )
                await cast(
                    Awaitable[Any],
                    client.ltrim("working:turns", -self.max_turns, -1),
                )
                return
            except Exception as e:
                logger.error(f"Redis add_turn failed: {e}. Falling back to SQLite.")

        await asyncio.to_thread(self._sqlite_add_turn, role, content, meta_json)

    def _sqlite_add_turn(self, role: str, content: str, meta_json: str) -> None:
        try:
            with self._sqlite_lock, self._get_sqlite_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "INSERT INTO working_turns (role, content, metadata) VALUES (?, ?, ?)",
                    (role, content, meta_json),
                )
                conn.commit()

                # Trim SQLite table to keep only the last max_turns
                cursor.execute(
                    """
                    DELETE FROM working_turns
                    WHERE id NOT IN (
                        SELECT id FROM working_turns
                        ORDER BY id DESC LIMIT ?
                    )
                """,
                    (self.max_turns,),
                )
                conn.commit()
        except Exception as e:
            logger.error(f"SQLite add_turn failed: {e}")

    async def get_recent_turns(self, limit: int | None = None) -> list[dict[str, Any]]:
        """Retrieve recent conversation turns in chronological order."""
        limit = limit or self.max_turns
        client = self._get_redis_client()
        if client is not None:
            try:
                # redis-py shares stubs across sync and async clients, so
                # cast the command return type to Awaitable for mypy.
                raw_turns = await cast(
                    Awaitable[list[Any]], client.lrange("working:turns", -limit, -1)
                )
                turns = []
                for rt in raw_turns:
                    t = json.loads(rt)
                    turns.append(
                        {
                            "role": t["role"],
                            "content": t["content"],
                            "metadata": json.loads(t["metadata"]),
                        }
                    )
                return turns
            except Exception as e:
                logger.error(
                    f"Redis get_recent_turns failed: {e}. Falling back to SQLite."
                )

        return await asyncio.to_thread(self._sqlite_get_recent_turns, limit)

    def _sqlite_get_recent_turns(self, limit: int) -> list[dict[str, Any]]:
        try:
            with self._sqlite_lock, self._get_sqlite_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT role, content, metadata FROM working_turns ORDER BY id DESC LIMIT ?",
                    (limit,),
                )
                rows = cursor.fetchall()
                # Reverse to restore chronological order (oldest to newest)
                reversed_rows = list(reversed(rows))
                return [
                    {
                        "role": row["role"],
                        "content": row["content"],
                        "metadata": json.loads(row["metadata"]),
                    }
                    for row in reversed_rows
                ]
        except Exception as e:
            logger.error(f"SQLite get_recent_turns failed: {e}")
            return []

    async def clear_turns(self) -> None:
        """Reset the active working memory turns (e.g. on new session starts)."""
        client = self._get_redis_client()
        if client is not None:
            try:
                await cast(Awaitable[Any], client.delete("working:turns"))
                return
            except Exception as e:
                logger.error(f"Redis clear_turns failed: {e}. Falling back to SQLite.")

        await asyncio.to_thread(self._sqlite_clear_turns)

    def _sqlite_clear_turns(self) -> None:
        try:
            with self._sqlite_lock, self._get_sqlite_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("DELETE FROM working_turns")
                conn.commit()
        except Exception as e:
            logger.error(f"SQLite clear_turns failed: {e}")

    # --- Short-Term Affect / Goals / Variables Synchronization ---

    async def set_state_var(self, key: str, value: Any) -> None:
        """Set a synced working memory variable (e.g. goals, short-term emotional states)."""
        val_str = json.dumps(value)
        client = self._get_redis_client()
        if client is not None:
            try:
                await cast(Awaitable[Any], client.hset("working:state", key, val_str))
                return
            except Exception as e:
                logger.error(
                    f"Redis set_state_var failed: {e}. Falling back to SQLite."
                )

        await asyncio.to_thread(self._sqlite_set_state_var, key, val_str)

    def _sqlite_set_state_var(self, key: str, val_str: str) -> None:
        try:
            with self._sqlite_lock, self._get_sqlite_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "INSERT INTO working_state (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    (key, val_str),
                )
                conn.commit()
        except Exception as e:
            logger.error(f"SQLite set_state_var failed: {e}")

    async def get_state_var(self, key: str, default: Any = None) -> Any:
        """Get a synced working memory variable."""
        client = self._get_redis_client()
        if client is not None:
            try:
                # See the lrange comment above re: redis-py's shared sync/async stubs.
                val_str = await cast(
                    "Awaitable[str | None]", client.hget("working:state", key)
                )
                if val_str is not None:
                    return json.loads(val_str)
                return default
            except Exception as e:
                logger.error(
                    f"Redis get_state_var failed: {e}. Falling back to SQLite."
                )

        return await asyncio.to_thread(self._sqlite_get_state_var, key, default)

    def _sqlite_get_state_var(self, key: str, default: Any = None) -> Any:
        try:
            with self._sqlite_lock, self._get_sqlite_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT value FROM working_state WHERE key = ?", (key,))
                row = cursor.fetchone()
                if row:
                    return json.loads(row["value"])
        except Exception as e:
            logger.error(f"SQLite get_state_var failed: {e}")
        return default
