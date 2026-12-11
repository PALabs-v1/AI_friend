"""Regression tests for the storage fixes in #308."""

import asyncio
import contextlib
import sqlite3
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.state.memory_records import ProcedureRecord
from app.state.memory_store import MemoryStore
from app.state.sqlite_fallback import SQLiteConnection, SQLitePool
from app.state.temporal_store import TemporalMemoryStore

SHARED = "We went to the lake every summer"


async def _seed(conn, id_, wing):
    await conn.execute(
        "INSERT INTO memories (id, content, raw_content, wing, embedding, "
        "recall_count) VALUES ($1, $2, $3, $4, $5, 0)",
        id_,
        SHARED,
        SHARED,
        wing,
        "[0.1,0.1]",
    )


@pytest.mark.asyncio
async def test_refresh_only_touches_the_recalled_memorys_wing():
    """The same sentence in two wings is two memories; recalling the personal
    one must not raise the recall count of the other wing's copy."""
    pool = SQLitePool(":memory:")
    store = MemoryStore(pool, MagicMock())
    store.qdrant_store.client = None
    try:
        async with pool.acquire() as conn:
            await _seed(conn, "personal-1", "personal")
            await _seed(conn, "work-1", "work")

        await store._refresh_memories([{"content": SHARED, "wing": "personal"}])

        async with pool.acquire() as conn:
            rows = await conn.fetch("SELECT id, recall_count FROM memories")
        counts = {row["id"]: row["recall_count"] for row in rows}
        assert counts == {"personal-1": 1, "work-1": 0}
    finally:
        await pool.close()


@pytest.mark.asyncio
async def test_postgres_refresh_filters_by_wing():
    conn = AsyncMock()
    pool = MagicMock()
    pool.acquire.return_value.__aenter__.return_value = conn
    store = MemoryStore(pool, None)
    store.qdrant_store.client = None

    await store._refresh_memories(
        [
            {"content": "a", "wing": "personal"},
            {"content": "b", "wing": "work"},
            {"content": "c", "wing": "personal"},
        ],
        current_valence=0.5,
    )

    calls = conn.execute.call_args_list
    assert len(calls) == 2
    by_wing = {call.args[-1]: call for call in calls}
    assert set(by_wing) == {"personal", "work"}
    personal = by_wing["personal"]
    assert "AND wing = $3" in personal.args[0]
    assert personal.args[1:] == (["a", "c"], 0.5, "personal")


class _RecordingConn:
    """An asyncpg-shaped connection that records the order of events."""

    def __init__(self, events, rows):
        self.events = events
        self.rows = rows

    async def fetch(self, query, *args):
        return self.rows

    async def execute(self, query, *args):
        self.events.append(("execute", query.split()[0].upper()))

    async def executemany(self, query, args):
        self.events.append(("executemany", query.split()[0].upper()))

    @contextlib.asynccontextmanager
    async def _transaction(self):
        self.events.append(("begin",))
        try:
            yield
        except BaseException:
            self.events.append(("rollback",))
            raise
        self.events.append(("commit",))

    def transaction(self):
        return self._transaction()


class _RecordingPool:
    def __init__(self, conn, events):
        self.conn = conn
        self.events = events

    @contextlib.asynccontextmanager
    async def _acquire(self):
        self.events.append(("acquire",))
        yield self.conn
        self.events.append(("release",))

    def acquire(self):
        return self._acquire()


@pytest.mark.asyncio
async def test_decay_writes_in_one_transaction_and_deletes_vectors_after_release():
    events = []
    conn = _RecordingConn(events, rows=[{"id": "old"}, {"id": "soft"}])
    pool = _RecordingPool(conn, events)
    store = MemoryStore(pool, None)
    store._compute_actr_decay = MagicMock(return_value=(["old"], [(0.4, "soft")]))
    store._cleanup_expired_archived_memories = AsyncMock()
    qdrant = MagicMock()

    def delete(**kwargs):
        events.append(("qdrant_delete",))

    qdrant.delete = delete
    store.qdrant_store.client = qdrant

    await store.apply_actr_decay(["x"])

    begin = events.index(("begin",))
    commit = events.index(("commit",))
    writes = [e for e in events if e[0] in ("execute", "executemany")]
    assert writes == [
        ("execute", "INSERT"),
        ("execute", "DELETE"),
        ("executemany", "UPDATE"),
    ]
    assert all(begin < events.index(w) < commit for w in writes)
    qdrant_at = events.index(("qdrant_delete",))
    last_release = max(i for i, e in enumerate(events) if e == ("release",))
    assert qdrant_at > last_release


@pytest.mark.asyncio
async def test_decay_rolls_back_when_the_delete_fails():
    events = []

    class FailingDelete(_RecordingConn):
        async def execute(self, query, *args):
            await super().execute(query, *args)
            if query.lstrip().upper().startswith("DELETE"):
                raise RuntimeError("delete failed")

    conn = FailingDelete(events, rows=[{"id": "old"}])
    store = MemoryStore(_RecordingPool(conn, events), None)
    store._compute_actr_decay = MagicMock(return_value=(["old"], []))
    store.qdrant_store.client = MagicMock()

    await store.apply_actr_decay(["x"])  # logs, does not raise

    assert ("rollback",) in events
    assert ("commit",) not in events
    store.qdrant_store.client.delete.assert_not_called()


@pytest.mark.asyncio
async def test_sqlite_pool_close_closes_its_connection(tmp_path):
    pool = SQLitePool(str(tmp_path / "x.db"))
    await pool.close()
    with pytest.raises(sqlite3.ProgrammingError):
        pool.connection.conn.execute("SELECT 1")
    await pool.close()  # a second close is harmless


@pytest.mark.asyncio
async def test_execute_binds_args_when_a_value_contains_semicolons(tmp_path):
    conn = SQLiteConnection(str(tmp_path / "x.db"))
    try:
        await conn.execute(
            'INSERT INTO sessions (id, metadata) VALUES ($1, \'{"note": "a;b;c"}\')',
            "s1",
        )
        row = await conn.fetchrow("SELECT id, metadata FROM sessions")
        assert row["id"] == "s1"
        assert "a;b;c" in row["metadata"]
    finally:
        await conn.close()


@pytest.mark.parametrize(
    ("stored", "expected"),
    [
        ("1765400000.5", 1765400000.5),
        ("2025-12-10T20:53:20+00:00", 1765400000.0),
        ("2025-12-10 20:53:20", 1765400000.0),
    ],
)
def test_get_procedure_reads_float_or_iso_created_at(stored, expected):
    store = TemporalMemoryStore(":memory:")
    asyncio.run(store.store_procedure(ProcedureRecord(procedure_id="p1", name="n")))
    with store._lock:
        store._connection.execute(
            "UPDATE procedures SET created_at = ? WHERE id = 'p1'", (stored,)
        )
        store._connection.commit()

    record = asyncio.run(store.get_procedure("p1"))

    assert record.created_at == pytest.approx(expected)
    assert datetime.fromtimestamp(record.created_at, UTC).year == 2025
    asyncio.run(store.close())


def test_bootstrap_adds_trust_columns_to_an_older_sessions_table(monkeypatch):
    import app.runtime_bootstrap as rb

    statements = []

    class FakeConn:
        async def execute(self, sql, *args):
            statements.append(" ".join(sql.split()))

        async def close(self):
            pass

    async def connect(dsn):
        return FakeConn()

    monkeypatch.setattr(rb.Config, "DATABASE_URL", "postgresql://x/y")
    monkeypatch.setattr(rb.asyncpg, "connect", connect, raising=False)
    monkeypatch.setattr(rb, "_clear_sqlite_fallback", lambda: None)

    asyncio.run(rb._ensure_database_schema())

    for column in ("trust_benevolence", "trust_competence", "trust_integrity"):
        assert (
            f"ALTER TABLE sessions ADD COLUMN IF NOT EXISTS {column} "
            "DOUBLE PRECISION DEFAULT 0.5"
        ) in statements
