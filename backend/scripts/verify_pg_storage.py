"""Check the #308 storage fixes against a real Postgres with pgvector.

The unit suite replaces asyncpg with a fake, so the advisory lock, the indexes
and the stop-word SQL only run for real here. Point it at a throwaway database:

    docker run -d --rm --name pg_storage -e POSTGRES_PASSWORD=t \\
        -e POSTGRES_DB=t -p 127.0.0.1:55439:5432 pgvector/pgvector:pg16
    PG_DSN=postgresql://postgres:t@127.0.0.1:55439/t \\
        PYTHONPATH=. python scripts/verify_pg_storage.py
    docker stop pg_storage

It writes rows and empties `memories`, so never point it at real data.
"""

import asyncio
import os
import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import asyncpg

from app.state import memory_store as memory_store_module
from app.state.memory_store import MemoryStore

SCHEMA = Path(__file__).resolve().parents[1] / "db" / "schema.sql"


def check(condition: bool, label: str) -> None:
    print(("ok    " if condition else "FAIL  ") + label)
    if not condition:
        sys.exit(1)


def make_store(pool) -> MemoryStore:
    graph = MagicMock(execute_query=AsyncMock(return_value=[]))
    store = MemoryStore(pool, graph)
    store.qdrant_store.client = None
    store.get_embedding = AsyncMock(return_value=[0.1] * store.embedding_dimension)
    return store


async def concurrent_writers(dsn: str) -> None:
    """Two pools stand in for two agent processes, so only the database lock
    can keep them apart."""
    pools = [await asyncpg.create_pool(dsn, min_size=1, max_size=2) for _ in "ab"]
    stores = [make_store(pool) for pool in pools]
    both_embedding = asyncio.Barrier(2)

    for store in stores:
        dimension = store.embedding_dimension

        async def embed(_content, dimension=dimension):
            await both_embedding.wait()
            return [0.1] * dimension

        store.get_embedding = embed

    content = "Two agents heard this at the same moment"
    results = await asyncio.wait_for(
        asyncio.gather(*(store.add_memory(content) for store in stores)), 30
    )
    rows = await pools[0].fetch(
        "SELECT recall_count FROM memories WHERE content = $1", content
    )
    check(results == [True, True], "both writers report success")
    check(
        [r["recall_count"] for r in rows] == [2], "they leave one row, recalled twice"
    )
    for pool in pools:
        await pool.close()


async def long_memory_and_index(pool) -> None:
    store = make_store(pool)
    # Past the btree entry limit, and not compressible below it.
    content = " ".join(f"word{i * 7919 % 100003}" for i in range(3000))
    check(await store.add_memory(content), f"a {len(content)}-character memory stores")
    check(await store.add_memory(content), "and repeating it is accepted")
    count = await pool.fetchval(
        "SELECT count(*) FROM memories WHERE content = $1", content
    )
    check(count == 1, "as the same row")

    async with pool.acquire() as conn, conn.transaction():
        await conn.execute("SET LOCAL enable_seqscan = off")
        for predicate, argument in (
            ("content = $1", content),
            ("content = ANY($1)", [content, "other"]),
        ):
            plan = await conn.fetch(
                f"EXPLAIN SELECT id FROM memories WHERE {predicate}", argument
            )
            check(
                any("memories_content_hash_idx" in row[0] for row in plan),
                f"`{predicate}` can use the hash index",
            )


async def stop_words(pool) -> None:
    await pool.execute("DELETE FROM memories")
    for word, age, rows in (("ancient", "2 days", 40), ("recent", "1 hour", 40)):
        for i in range(rows):
            await pool.execute(
                "INSERT INTO memories (content, created_at) "
                "VALUES ($1, now() - $2::text::interval)",
                f"{word} note number{i}",
                age,
            )
    store = make_store(pool)
    await store._update_dynamic_stop_words()
    check(
        {"ancient", "recent", "note"} <= store._db_stop_words,
        "under the sample limit every row is counted",
    )
    memory_store_module.STOP_WORD_SAMPLE = 40
    await store._update_dynamic_stop_words()
    check("recent" in store._db_stop_words, "over it the newest rows are counted")
    check("ancient" not in store._db_stop_words, "and older ones are left out")


async def main() -> None:
    dsn = os.environ["PG_DSN"]
    pool = await asyncpg.create_pool(dsn, min_size=1, max_size=4)
    schema = SCHEMA.read_text(encoding="utf-8")
    async with pool.acquire() as conn:
        await conn.execute(schema)
        await conn.execute(schema)
    check(True, "schema.sql applies twice")
    await pool.execute("DELETE FROM memories")
    await long_memory_and_index(pool)
    await concurrent_writers(dsn)
    await stop_words(pool)
    await pool.execute("DELETE FROM memories")
    await pool.close()


if __name__ == "__main__":
    asyncio.run(main())
