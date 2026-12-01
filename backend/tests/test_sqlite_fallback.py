import asyncio
import sqlite3
import time
from unittest.mock import MagicMock

import pytest

from app.state.memory_store import MemoryStore
from app.state.sqlite_fallback import SQLiteConnection, SQLitePool


def test_update_returning_persists_after_reconnect(tmp_path):
    """A plain `UPDATE ... RETURNING` write must survive a reconnect.

    `fetchrow`/`fetch` run `RETURNING` statements, which sqlite3 opens an
    implicit transaction for just like any other DML. Without an explicit
    commit the write sits uncommitted and is lost when the connection
    (re)opens - which is exactly what happens on process restart.
    """
    db_path = str(tmp_path / "fallback.db")
    conn = SQLiteConnection(db_path)
    asyncio.run(conn.execute("INSERT INTO sessions (id) VALUES ($1)", "s1"))

    asyncio.run(
        conn.fetchrow(
            "UPDATE sessions SET trust_benevolence = $1 WHERE id = $2 RETURNING id",
            0.9,
            "s1",
        )
    )

    # Simulate a fresh process picking the file back up.
    reopened = sqlite3.connect(db_path)
    row = reopened.execute(
        "SELECT trust_benevolence FROM sessions WHERE id = 's1'"
    ).fetchone()
    reopened.close()

    assert row[0] == 0.9


def test_fetchval_on_mutating_returning_statement_persists(tmp_path):
    """`fetchval` never committed at all, unlike `fetch`/`fetchrow`, so an
    `UPDATE ... RETURNING <col>` read through it (a normal way to read back a
    single updated value) ran successfully and then silently lost the write
    on reconnect - regardless of the query's keyword prefix.
    """
    db_path = str(tmp_path / "fallback.db")
    conn = SQLiteConnection(db_path)
    asyncio.run(conn.execute("INSERT INTO sessions (id) VALUES ($1)", "s1"))

    result = asyncio.run(
        conn.fetchval(
            "UPDATE sessions SET trust_competence = $1 WHERE id = $2 RETURNING trust_competence",
            0.42,
            "s1",
        )
    )
    assert result == 0.42

    reopened = sqlite3.connect(db_path)
    row = reopened.execute(
        "SELECT trust_competence FROM sessions WHERE id = 's1'"
    ).fetchone()
    reopened.close()

    assert row[0] == 0.42


async def test_execute_does_not_block_the_event_loop(tmp_path):
    """P2-6 (M2-P3): `SQLiteConnection`'s methods were `async def` with no
    `await` inside them -- coroutines that never yield. Because every agent
    in this mesh runs one asyncio loop, a slow SQLite call used to stall the
    NATS client and every other in-flight cognitive turn for its full
    duration, not just the caller. This proves `execute()` now genuinely
    yields: a concurrent task keeps making progress while a (deliberately
    slowed) query runs on its own worker thread.
    """
    db_path = str(tmp_path / "yield.db")
    conn = SQLiteConnection(db_path)

    real_sync_execute = conn._sync_execute

    def slow_sync_execute(query, args):
        time.sleep(0.2)
        return real_sync_execute(query, args)

    conn._sync_execute = slow_sync_execute

    ticks = 0

    async def ticker():
        nonlocal ticks
        while True:
            ticks += 1
            await asyncio.sleep(0.01)

    ticker_task = asyncio.create_task(ticker())
    await conn.execute("INSERT INTO sessions (id) VALUES ($1)", "s1")
    ticker_task.cancel()

    # ~0.2s of blocking sleep against a 0.01s tick interval. A genuinely
    # blocked loop lets this advance zero or one times regardless of how
    # long the sleep runs, since nothing can service it until the single
    # thread that's blocking returns.
    assert ticks >= 10


async def _seed_row(conn, *, id_, minutes_ago):
    """Insert one `memories` row with a distinct, ordered `last_recalled_at`."""
    await conn.execute(
        "INSERT INTO memories "
        "(id, content, raw_content, wing, embedding, last_recalled_at) "
        "VALUES ($1, $2, $3, $4, $5, datetime('now', $6))",
        id_,
        f"memory {id_}",
        f"memory {id_}",
        "personal",
        "[0.1,0.1]",
        f"-{minutes_ago} minutes",
    )


def test_sqlite_candidate_fetch_does_not_scan_the_whole_table():
    """P2-6 (M2-P3): `SELECT * FROM memories WHERE wing = ?` had no LIMIT at
    all, unlike its Postgres sibling (`_fetch_postgres_candidates`, which
    already receives `candidate_limit`). This seeds more rows than the
    requested limit and checks the cap is actually respected, and that the
    most-recently-recalled rows are the ones kept rather than an arbitrary
    slice.
    """
    pool = SQLitePool(":memory:")
    store = MemoryStore(pool, MagicMock())
    store.qdrant_store.client = None

    async def run():
        async with pool.acquire() as conn:
            # Oldest first: id "m0" is the most recently recalled (0 minutes
            # ago), "m4" the least (4 minutes ago).
            for i in range(5):
                await _seed_row(conn, id_=f"m{i}", minutes_ago=i)

            raw_candidates, _now_ts = await store._fetch_sqlite_candidates(
                conn,
                query_vector=[0.1, 0.1],
                wing="personal",
                room=None,
                excluded=set(),
                threshold=-999.0,
                current_valence=0.0,
                current_arousal=0.5,
                current_cortisol=0.0,
                current_time=None,
                candidate_limit=3,
            )
            return raw_candidates

    raw_candidates = asyncio.run(run())

    assert len(raw_candidates) == 3
    returned_ids = {c["id"] for c in raw_candidates}
    assert returned_ids == {"m0", "m1", "m2"}


# A non-default value in every column except `id`, so an overwritten or
# defaulted value cannot pass for a preserved one.
_FILLED_ROW = {
    "content": "kept",
    "raw_content": "kept raw",
    "wing": "work",
    "room": "desk",
    "embedding": "[0.1, 0.2]",
    "embedding_model": "some-model",
    "embedding_dim": 2,
    "importance_score": 0.91,
    "emotional_weight": 0.37,
    "valence": -0.62,
    "certainty": 0.13,
    "source": "agent",
    "recall_count": 12,
    "last_recalled_at": "2020-02-03 04:05:06",
    "created_at": "2019-01-02 03:04:05",
    "metadata": '{"k": 1}',
    "speaker": "bo",
    "record_type": "belief",
    "valid_from": "2020-01-01",
    "valid_until": "2021-01-01",
    "contradicts_id": "3",
    "lifespan_stage": "stage",
    "crisis": "crisis",
    "virtue": "virtue",
    "relations": "relations",
    "relation_circles": "circles",
    "modality": "text",
}

# Every column `memories` and `archived_memories` must have after an upgrade.
# Spelled out here, not read from the module, so a dropped column fails.
_MEMORY_COLUMNS = {"id", *_FILLED_ROW}

# Startup adds these to an old `archived_memories` table. It does not recreate
# base columns such as `raw_content` on that table.
_ARCHIVE_ADDED_COLUMNS = {
    "embedding_model",
    "embedding_dim",
    "speaker",
    "record_type",
    "valid_from",
    "valid_until",
    "contradicts_id",
    "lifespan_stage",
    "crisis",
    "virtue",
    "relations",
    "relation_circles",
    "modality",
}

# What a row gets when the old table had only `id`, `content` and `wing`.
# The two timestamps default to the upgrade time and are checked separately.
_DEFAULTED_ROW = dict.fromkeys(_FILLED_ROW) | {
    "content": "bare",
    "raw_content": "",
    "wing": "work",
    "importance_score": 0.5,
    "emotional_weight": 0.0,
    "valence": 0.0,
    "certainty": 1.0,
    "source": "user",
    "recall_count": 0,
    "metadata": "{}",
    "record_type": "episode",
}


@pytest.mark.parametrize(
    ("old_values", "expected"),
    [
        (_FILLED_ROW, _FILLED_ROW),
        ({"content": "bare", "wing": "work"}, _DEFAULTED_ROW),
    ],
    ids=["every-column-filled", "oldest-layout"],
)
def test_old_database_is_upgraded_in_place_and_keeps_its_rows(
    tmp_path, old_values, expected
):
    """Startup must bring an old file up to date without losing data.

    Covers the one destructive step: a `memories` table with an INTEGER id is
    copied into a TEXT-id table and the original is dropped. Columns the old
    table had must survive; missing ones get their defaults. The result is
    read through a separate plain connection, so an upgrade that never reached
    disk fails. `wing` is in both layouts because startup indexes it before
    any migration runs.
    """
    db_path = str(tmp_path / "old.db")
    declared = ", ".join(["id INTEGER PRIMARY KEY", *old_values])
    placeholders = ", ".join("?" * (len(old_values) + 1))
    old = sqlite3.connect(db_path)
    old.executescript(
        f"""
        CREATE TABLE memories ({declared});
        CREATE TABLE sessions (id TEXT PRIMARY KEY, trust_competence REAL);
        INSERT INTO sessions VALUES ('s1', 0.9);
        CREATE TABLE archived_memories (id TEXT PRIMARY KEY, content TEXT);
        INSERT INTO archived_memories VALUES ('a1', 'archived');
        CREATE TABLE vocabulary (term TEXT PRIMARY KEY, times_seen INTEGER);
        INSERT INTO vocabulary VALUES ('tea', 3);
        """
    )
    old.execute(
        f"INSERT INTO memories VALUES ({placeholders})", (7, *old_values.values())
    )
    old.commit()
    old.close()

    def check_file():
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row

        def columns(table):
            return {r[1]: r[2] for r in conn.execute(f"PRAGMA table_info({table})")}

        def only_row(table):
            rows = conn.execute(f"SELECT * FROM {table}").fetchall()
            assert len(rows) == 1
            return dict(rows[0])

        try:
            assert columns("memories")["id"] == "TEXT"
            assert set(columns("memories")) == _MEMORY_COLUMNS
            assert set(columns("archived_memories")) == (
                {"id", "content"} | _ARCHIVE_ADDED_COLUMNS
            )
            assert not columns("memories_new")

            memory = only_row("memories")
            assert memory.pop("id") == "7"
            for stamp in ("last_recalled_at", "created_at"):
                if expected[stamp] is None:
                    assert memory.pop(stamp)
                else:
                    assert memory.pop(stamp) == expected[stamp]
            assert memory == {k: expected[k] for k in memory}

            session = only_row("sessions")
            assert session["trust_benevolence"] == 0.5
            assert session["trust_competence"] == 0.9
            assert session["trust_integrity"] == 0.5
            archived = only_row("archived_memories")
            assert (archived["id"], archived["content"]) == ("a1", "archived")
            assert archived["record_type"] == "episode"
            assert {"embedding_model", "embedding_dim"} <= set(columns("vocabulary"))
            assert only_row("vocabulary")["times_seen"] == 3
        finally:
            conn.close()

    # Twice: the second start runs against the already upgraded file.
    for _ in range(2):
        SQLiteConnection(db_path).conn.close()
        check_file()
