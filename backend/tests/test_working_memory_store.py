import asyncio
import threading
from unittest.mock import MagicMock

import pytest
import redis.asyncio as aioredis

from app.state import working_memory_store as working_memory_module
from app.state.working_memory_store import WorkingMemoryStore


def _make_store(db_path: str) -> WorkingMemoryStore:
    """A store with no reachable Redis, forced onto the SQLite fallback."""
    return WorkingMemoryStore(
        redis_host="127.0.0.1",
        redis_port=1,  # nothing listens here; connect fails fast
        db_path=db_path,
        max_turns=8,
    )


class _FakeSyncProbe:
    def __init__(self, *, ping_error: Exception | None = None):
        self.ping_error = ping_error
        self.ping_calls = 0
        self.closed = False

    def ping(self) -> bool:
        self.ping_calls += 1
        if self.ping_error is not None:
            raise self.ping_error
        return True

    def close(self) -> None:
        self.closed = True


class _FakeAsyncRedis:
    """Minimal in-memory redis.asyncio stand-in that fails if shared across loops."""

    def __init__(self, state: dict | None = None, *, fail_commands: bool = False):
        self.state = state if state is not None else {"turns": [], "hash": {}}
        self.fail_commands = fail_commands
        self.bound_loop: asyncio.AbstractEventLoop | None = None
        self.used_loops: list[asyncio.AbstractEventLoop] = []
        self.aclose_calls = 0

    def _record_loop(self) -> None:
        loop = asyncio.get_running_loop()
        if self.bound_loop is None:
            self.bound_loop = loop
        elif self.bound_loop is not loop:
            raise RuntimeError("fake redis.asyncio client shared across event loops")
        self.used_loops.append(loop)
        if self.fail_commands:
            raise ConnectionError("redis command failed")

    async def rpush(self, key: str, value: str) -> int:
        self._record_loop()
        assert key == "working:turns"
        self.state["turns"].append(value)
        return len(self.state["turns"])

    async def ltrim(self, key: str, start: int, end: int) -> str:
        self._record_loop()
        assert key == "working:turns"
        turns = self.state["turns"]
        n = len(turns)
        s = max(n + start, 0) if start < 0 else start
        e = n + end if end < 0 else end
        self.state["turns"] = turns[s : e + 1] if e >= s else []
        return "OK"

    async def lrange(self, key: str, start: int, end: int) -> list[str]:
        self._record_loop()
        assert key == "working:turns"
        turns = self.state["turns"]
        n = len(turns)
        s = max(n + start, 0) if start < 0 else start
        e = n + end if end < 0 else end
        return list(turns[s : e + 1]) if e >= s else []

    async def delete(self, key: str) -> int:
        self._record_loop()
        assert key == "working:turns"
        had = 1 if self.state["turns"] else 0
        self.state["turns"].clear()
        return had

    async def hset(self, name: str, key: str, value: str) -> int:
        self._record_loop()
        assert name == "working:state"
        is_new = 0 if key in self.state["hash"] else 1
        self.state["hash"][key] = value
        return is_new

    async def hget(self, name: str, key: str) -> str | None:
        self._record_loop()
        assert name == "working:state"
        return self.state["hash"].get(key)

    async def aclose(self) -> None:
        loop = asyncio.get_running_loop()
        if self.bound_loop is not None and self.bound_loop is not loop:
            raise RuntimeError("aclose() called on a different event loop")
        self.aclose_calls += 1


def test_add_turn_and_get_recent_turns_do_not_block_the_event_loop(tmp_path):
    """`add_turn`/`get_recent_turns` must run their blocking I/O off the loop.

    Regression for C7: these were plain `def` methods doing blocking sqlite3
    (and, with Redis reachable, blocking `redis.Redis`) calls. Called directly
    from async code (as scripts/research/estimate_realtime_latency.py does),
    they stalled the event loop for the duration of the I/O. A concurrently
    scheduled task should keep making progress while add_turn runs.
    """
    store = _make_store(str(tmp_path / "working.db"))
    progress = []

    async def ticker():
        for i in range(20):
            progress.append(i)
            await asyncio.sleep(0.001)

    async def run():
        try:
            ticker_task = asyncio.create_task(ticker())
            await store.add_turn(role="user", content="hello", metadata={"i": 0})
            await asyncio.sleep(0)  # let the ticker get scheduled at least once
            await ticker_task
            return await store.get_recent_turns(limit=8)
        finally:
            await store.close()

    turns = asyncio.run(run())

    assert len(progress) == 20
    assert len(turns) == 1
    assert turns[0]["content"] == "hello"


def test_add_turn_runs_off_the_calling_thread(tmp_path):
    """SQLite fallback work must happen in a worker thread, not inline on the
    caller's thread - otherwise wrapping it in `async def` is theater."""
    store = _make_store(str(tmp_path / "working.db"))
    caller_thread = threading.current_thread()
    seen_threads = []

    original = store._sqlite_add_turn

    def spy(*args, **kwargs):
        seen_threads.append(threading.current_thread())
        return original(*args, **kwargs)

    store._sqlite_add_turn = spy

    async def run():
        try:
            await store.add_turn(role="user", content="hi")
        finally:
            await store.close()

    asyncio.run(run())

    assert len(seen_threads) == 1
    assert seen_threads[0] is not caller_thread


def test_state_var_roundtrip_via_sqlite_fallback(tmp_path):
    store = _make_store(str(tmp_path / "working.db"))

    async def run():
        try:
            await store.set_state_var("mood", {"valence": 0.4})
            return await store.get_state_var("mood")
        finally:
            await store.close()

    result = asyncio.run(run())
    assert result == {"valence": 0.4}


def test_state_var_roundtrip_for_session_state_shape(tmp_path):
    """Phase 2B: `SessionState.to_dict()`'s shape is exactly what
    `persist_session_state`/`load_session_state` round-trip through
    `set_state_var`/`get_state_var` -- this store's first real production
    caller. Written directly against the dict shape (not importing
    `SessionState`) so this file stays a `WorkingMemoryStore`-only test."""
    store = _make_store(str(tmp_path / "working.db"))
    session_state_dict = {
        "turn_id": "t1",
        "utterance_id": "u1",
        "speculative": True,
        "active_interruption": "stop",
        "started_at": 123.0,
    }

    async def run():
        try:
            await store.set_state_var("session_state", session_state_dict)
            return await store.get_state_var("session_state")
        finally:
            await store.close()

    result = asyncio.run(run())
    assert result == session_state_dict


def test_clear_turns_empties_the_store(tmp_path):
    store = _make_store(str(tmp_path / "working.db"))

    async def run():
        try:
            await store.add_turn(role="user", content="hi")
            await store.clear_turns()
            return await store.get_recent_turns()
        finally:
            await store.close()

    turns = asyncio.run(run())
    assert turns == []


def test_sqlite_fallback_reuses_one_connection_across_calls(tmp_path):
    """L2: every fallback method used to call `_get_sqlite_connection()`,
    which opened a brand new `sqlite3.connect()` handle (and never explicitly
    closed it - `sqlite3.Connection.__exit__` only commits/rolls back, it
    doesn't close) on every single call. The store should open one connection
    for its lifetime and hand back that same object every time.
    """
    store = _make_store(str(tmp_path / "working.db"))

    async def run():
        try:
            await store.add_turn(role="user", content="one")
            conn_after_first_call = store._sqlite_conn
            await store.add_turn(role="user", content="two")
            await store.get_recent_turns()
            await store.set_state_var("k", "v")
            assert store._sqlite_conn is conn_after_first_call
            return conn_after_first_call
        finally:
            await store.close()

    conn_after_first_call = asyncio.run(run())

    assert conn_after_first_call is not None
    assert store._sqlite_conn is None


@pytest.mark.asyncio
async def test_init_ping_succeeds_inside_running_event_loop_with_real_async_client(
    tmp_path, monkeypatch
):
    """Construction stays sync (safe even inside a running event loop) and
    stores a real `redis.asyncio.Redis` client after closing the ping probe."""
    probes: list[_FakeSyncProbe] = []

    def sync_factory(**_kwargs):
        probe = _FakeSyncProbe()
        probes.append(probe)
        return probe

    monkeypatch.setattr(working_memory_module.redis, "Redis", sync_factory)

    store = WorkingMemoryStore(
        redis_host="127.0.0.1",
        redis_port=6379,
        db_path=str(tmp_path / "working.db"),
    )
    try:
        assert len(probes) == 1
        assert probes[0].ping_calls == 1
        assert probes[0].closed is True
        assert isinstance(store.redis_client, aioredis.Redis)
    finally:
        await store.close()
    assert store.redis_client is None


@pytest.mark.asyncio
async def test_redis_operations_use_async_client_directly_without_to_thread(
    tmp_path, monkeypatch
):
    """Redis operations run directly on `redis.asyncio` without `asyncio.to_thread`."""
    probe = _FakeSyncProbe()
    fake_async = _FakeAsyncRedis()
    monkeypatch.setattr(working_memory_module.redis, "Redis", lambda **_k: probe)
    monkeypatch.setattr(
        working_memory_module.aioredis, "Redis", lambda **_k: fake_async
    )

    to_thread_calls = []
    real_to_thread = asyncio.to_thread

    async def spy_to_thread(func, /, *args, **kwargs):
        to_thread_calls.append(func)
        return await real_to_thread(func, *args, **kwargs)

    monkeypatch.setattr(working_memory_module.asyncio, "to_thread", spy_to_thread)

    store = WorkingMemoryStore(
        redis_host="127.0.0.1",
        redis_port=6379,
        db_path=str(tmp_path / "working.db"),
        max_turns=2,
    )
    try:
        await store.add_turn("user", "one", {"i": 1})
        await store.add_turn("assistant", "two", {"i": 2})
        await store.add_turn("user", "three", {"i": 3})
        turns = await store.get_recent_turns()
        assert [t["content"] for t in turns] == ["two", "three"]
        assert turns[1]["metadata"] == {"i": 3}

        await store.set_state_var("mood", {"valence": 0.7})
        assert await store.get_state_var("mood") == {"valence": 0.7}
        assert await store.get_state_var("missing", "fallback") == "fallback"

        await store.clear_turns()
        assert await store.get_recent_turns() == []
        assert to_thread_calls == []
    finally:
        await store.close()

    assert fake_async.aclose_calls == 1


@pytest.mark.asyncio
async def test_runtime_redis_failure_falls_back_to_sqlite_and_initializes_schema(
    tmp_path, monkeypatch
):
    """When Redis succeeds at __init__ but a later command fails, the store
    lazily initializes SQLite off the event loop and preserves fallback data."""
    probe = _FakeSyncProbe()
    failing_async = _FakeAsyncRedis(fail_commands=True)
    db_path = tmp_path / "nested" / "working.db"

    monkeypatch.setattr(working_memory_module.redis, "Redis", lambda **_k: probe)
    monkeypatch.setattr(
        working_memory_module.aioredis, "Redis", lambda **_k: failing_async
    )

    store = WorkingMemoryStore(
        redis_host="127.0.0.1",
        redis_port=6379,
        db_path=str(db_path),
        max_turns=2,
    )
    assert store.redis_client is failing_async
    assert not db_path.exists()

    caller_thread = threading.current_thread()
    seen_threads: list[threading.Thread] = []
    real_sqlite_add_turn = store._sqlite_add_turn

    def spy_sqlite_add_turn(*args, **kwargs):
        seen_threads.append(threading.current_thread())
        return real_sqlite_add_turn(*args, **kwargs)

    store._sqlite_add_turn = spy_sqlite_add_turn

    try:
        await store.add_turn("user", "alpha", {"n": 1})
        await store.add_turn("assistant", "beta", {"n": 2})
        await store.add_turn("user", "gamma", {"n": 3})
        turns = await store.get_recent_turns()
        assert [t["content"] for t in turns] == ["beta", "gamma"]

        await store.set_state_var("session_state", {"turn_id": "t-9"})
        assert await store.get_state_var("session_state") == {"turn_id": "t-9"}

        await store.clear_turns()
        assert await store.get_recent_turns() == []
        assert len(seen_threads) == 3
        assert all(t is not caller_thread for t in seen_threads)
    finally:
        await store.close()


def test_separate_event_loops_do_not_share_async_redis_client(tmp_path, monkeypatch):
    """One WorkingMemoryStore used across distinct event loops must create a
    per-loop redis.asyncio client instead of reusing Loop 1's client on Loop 2."""
    shared_state = {"turns": [], "hash": {}}
    probe = _FakeSyncProbe()
    created_clients: list[_FakeAsyncRedis] = []

    def async_factory(**_kwargs):
        client = _FakeAsyncRedis(shared_state)
        created_clients.append(client)
        return client

    monkeypatch.setattr(working_memory_module.redis, "Redis", lambda **_k: probe)
    monkeypatch.setattr(working_memory_module.aioredis, "Redis", async_factory)

    store = WorkingMemoryStore(
        redis_host="127.0.0.1",
        redis_port=6379,
        db_path=str(tmp_path / "working.db"),
    )
    assert len(created_clients) == 1

    async def phase1():
        await store.add_turn("user", "loop-one")
        await store.set_state_var("k", "v1")

    async def phase2():
        turns = await store.get_recent_turns()
        val = await store.get_state_var("k")
        await store.close()
        return turns, val

    asyncio.run(phase1())
    turns, val = asyncio.run(phase2())

    assert [t["content"] for t in turns] == ["loop-one"]
    assert val == "v1"
    assert len(created_clients) == 2
    assert created_clients[0].bound_loop is not created_clients[1].bound_loop
    # Loop 1 was closed without calling store.close() on it, so Loop 2's close()
    # must close Loop 2's client and must not touch Loop 1's dead-loop client.
    assert created_clients[0].aclose_calls == 0
    assert created_clients[1].aclose_calls == 1


def test_open_separate_event_loops_get_isolated_clients_and_close_independently(
    tmp_path, monkeypatch
):
    """When two event loops are both alive, each gets its own redis.asyncio
    client and closes only its own client."""
    shared_state = {"turns": [], "hash": {}}
    probe = _FakeSyncProbe()
    created_clients: list[_FakeAsyncRedis] = []

    def async_factory(**_kwargs):
        client = _FakeAsyncRedis(shared_state)
        created_clients.append(client)
        return client

    monkeypatch.setattr(working_memory_module.redis, "Redis", lambda **_k: probe)
    monkeypatch.setattr(working_memory_module.aioredis, "Redis", async_factory)

    store = WorkingMemoryStore(
        redis_host="127.0.0.1",
        redis_port=6379,
        db_path=str(tmp_path / "working.db"),
    )
    loop1 = asyncio.new_event_loop()
    loop2 = asyncio.new_event_loop()
    try:
        loop1.run_until_complete(store.add_turn("user", "from-loop-1"))
        loop2.run_until_complete(store.add_turn("assistant", "from-loop-2"))
        turns = loop2.run_until_complete(store.get_recent_turns())
        assert [t["content"] for t in turns] == ["from-loop-1", "from-loop-2"]
        assert len(created_clients) == 2

        loop2.run_until_complete(store.close())
        assert created_clients[1].aclose_calls == 1
        assert created_clients[0].aclose_calls == 0
        # Loop 1 is still open and retains its client until Loop 1 closes it.
        assert store.redis_client is not None

        loop1.run_until_complete(store.close())
        assert created_clients[0].aclose_calls == 1
        assert store.redis_client is None
    finally:
        loop1.close()
        loop2.close()


@pytest.mark.asyncio
async def test_close_is_idempotent_and_closes_sqlite_off_loop(tmp_path):
    store = _make_store(str(tmp_path / "working.db"))
    await store.add_turn("user", "hello")
    assert store._sqlite_conn is not None

    caller_thread = threading.current_thread()
    close_threads: list[threading.Thread] = []
    real_close_sqlite = store._close_sqlite

    def spy_close_sqlite():
        close_threads.append(threading.current_thread())
        return real_close_sqlite()

    store._close_sqlite = spy_close_sqlite
    mock_client = MagicMock()
    mock_client.aclose = MagicMock(side_effect=lambda: asyncio.sleep(0))
    store.redis_client = mock_client

    await store.close()
    await store.close()  # second close is a harmless no-op

    assert len(close_threads) == 1
    assert close_threads[0] is not caller_thread
    assert store._sqlite_conn is None
    assert store.redis_client is None
    mock_client.aclose.assert_called_once()
