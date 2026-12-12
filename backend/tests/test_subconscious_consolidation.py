"""
Unit Tests for Subconscious Memory Consolidation & ACT-R Offline Fallbacks.
"""

import asyncio
import time
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.agents import subconscious_agent as subconscious_module
from app.agents.subconscious_agent import SubconsciousAgent
from app.cognitive.learning import (
    EPISODIC_CANCELLED,
    EPISODIC_FAILED,
    EPISODIC_SAVED,
    EPISODIC_SKIPPED,
    EpisodicWriteResult,
    ReflectionService,
    await_episodic_result,
    consolidation_key_for,
)
from app.config import Config
from app.state.conversation_store import ConversationHistoryStore
from app.state.memory_store import MemoryStore


@pytest.mark.asyncio
async def test_sqlite_in_memory_persistence(mock_llm_service, mock_graph_db):
    """Verify that asyncpg/sqlite mock pool can write and fetch conversations completely offline."""
    store = ConversationHistoryStore()

    # Initialize the database (this will trigger schema creation inside our in-memory SQLite connection)
    await store.initialize()

    # 1. Start a session
    session_id = await store.start_session()
    assert session_id is not None

    # 2. Log messages
    await store.log_message("user", "Hello! Tell me about cognitive architectures.")
    await store.log_message(
        "assistant", "ACT-R structures short-term and long-term memory elements."
    )

    # 3. Retrieve recent unconsolidated messages via MemoryStore
    mem_store = MemoryStore(pool=store.pool, graph_db=mock_graph_db)
    mem_store.get_embedding = AsyncMock(return_value=[0.1] * 768)

    episodes = await mem_store.get_recent_unconsolidated_episodes(limit=5)
    assert len(episodes) == 2
    roles = {ep["role"] for ep in episodes}
    assert "user" in roles
    assert "assistant" in roles

    await store.close()
    await mem_store.close()


@pytest.mark.asyncio
async def test_sqlite_cosine_similarity_fallback(mock_llm_service):
    """Verify that Python-backed SQLite Cosine Similarity fallback yields correct scores."""
    store = ConversationHistoryStore()
    await store.initialize()

    mock_graph = MagicMock()
    mock_graph.execute_query = AsyncMock(return_value=[])
    mem_store = MemoryStore(pool=store.pool, graph_db=mock_graph)
    mem_store.qdrant_store.client = None

    # Seed embeddings manually
    # Memory 1: Vector aligned with query
    # Memory 2: Vector orthogonal to query
    query_vector = [1.0, 0.0, 0.0] + [0.0] * 765
    aligned_vector = [0.9, 0.1, 0.0] + [0.0] * 765
    orthogonal_vector = [0.0, 1.0, 0.0] + [0.0] * 765

    async def mock_get_embedding(text):
        if "query" in text:
            return query_vector
        if "aligned" in text:
            return aligned_vector
        return orthogonal_vector

    mem_store.get_embedding = mock_get_embedding

    # Add memories manually to bypass pgvector schema inserts
    async with store.pool.acquire() as conn:
        # We need to create memories table since it is part of pgvector
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS memories (
                id TEXT PRIMARY KEY,
                content TEXT,
                raw_content TEXT,
                wing TEXT,
                room TEXT,
                embedding TEXT,
                importance_score REAL,
                emotional_weight REAL,
                valence REAL,
                certainty REAL,
                source TEXT,
                metadata TEXT,
                recall_count INTEGER,
                last_recalled_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                lifespan_stage TEXT,
                crisis TEXT,
                virtue TEXT,
                relations TEXT,
                relation_circles TEXT,
                modality TEXT
            )
        """)
        await conn.execute("DELETE FROM memories;")

    # Store memories
    res1 = await mem_store.add_memory(
        "aligned memory",
        raw_content="aligned raw",
        wing="personal",
        importance=0.8,
        valence=0.5,
    )
    res2 = await mem_store.add_memory(
        "orthogonal memory",
        raw_content="orthogonal raw",
        wing="personal",
        importance=0.3,
        valence=-0.5,
    )

    assert res1 is True
    assert res2 is True

    # Search memories
    results = await mem_store.search_memories(
        "query text", wing="personal", threshold=-5.0, limit=2
    )
    assert len(results) == 2

    # Aligned memory should have higher similarity and score
    assert results[0]["content"] == "aligned memory"

    await store.close()
    await mem_store.close()


@pytest.mark.asyncio
async def test_memory_decay_loop(mock_llm_service):
    """Verify that ACT-R memory decay successfully scales down base importance scores."""
    store = ConversationHistoryStore()
    await store.initialize()

    mock_graph = MagicMock()
    mock_graph.execute_query = AsyncMock(return_value=[])
    mem_store = MemoryStore(pool=store.pool, graph_db=mock_graph)
    mem_store.get_embedding = AsyncMock(return_value=[0.1] * 768)

    # Create the memories table
    async with store.pool.acquire() as conn:
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS memories (
                id TEXT PRIMARY KEY,
                content TEXT,
                raw_content TEXT,
                wing TEXT,
                room TEXT,
                embedding TEXT,
                importance_score REAL,
                emotional_weight REAL,
                valence REAL,
                certainty REAL,
                source TEXT,
                metadata TEXT,
                recall_count INTEGER,
                last_recalled_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                lifespan_stage TEXT,
                crisis TEXT,
                virtue TEXT,
                relations TEXT,
                relation_circles TEXT,
                modality TEXT
            )
        """)

    await mem_store.add_memory("Test memory to decay", importance=0.6)

    # Decay the memory
    await mem_store.apply_actr_decay(["Test memory to decay"])

    # Verify importance score is decayed
    async with store.pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT importance_score FROM memories WHERE content = 'Test memory to decay'"
        )
        assert abs(row["importance_score"] - 0.48) < 1e-5

    await store.close()
    await mem_store.close()


@pytest.mark.asyncio
async def test_subconscious_consolidation_pipeline(mock_llm_service, mock_graph_db):
    """Verify that the SubconsciousAgent runs a full fact-extraction & consolidation pass."""
    orig_bypass = getattr(Config, "TESTING_CONSOLIDATION_BYPASS_SILENCE", False)

    store = ConversationHistoryStore()
    mem_store = None
    try:
        await store.initialize()

        # Create memories and config tables
        async with store.pool.acquire() as conn:
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS memories (
                    id TEXT PRIMARY KEY,
                    content TEXT,
                    raw_content TEXT,
                    wing TEXT,
                    room TEXT,
                    embedding TEXT,
                    importance_score REAL,
                    emotional_weight REAL,
                    valence REAL,
                    certainty REAL,
                    source TEXT,
                    metadata TEXT,
                    recall_count INTEGER,
                    last_recalled_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    lifespan_stage TEXT,
                    crisis TEXT,
                    virtue TEXT,
                    relations TEXT,
                    relation_circles TEXT,
                    modality TEXT
                )
            """)

        mem_store = MemoryStore(pool=store.pool, graph_db=mock_graph_db)
        mem_store.get_embedding = AsyncMock(return_value=[0.1] * 768)

        # Seed a conversation episode
        await store.start_session()
        await store.log_message(
            "user", "My favorite programming language is Python because it feels clean."
        )

        # Initialize reflection service with mocked LLM and GraphDB
        mock_llm_service.generate.return_value = '[{"subject": "User", "relation": "LIKES", "object": "Python", "type": "Preference", "confidence": 0.9, "reason": "Explicitly stated favorite language"}]'

        ref_service = ReflectionService(
            llm_service=mock_llm_service, graph_store=mock_graph_db, pg_vector=mem_store
        )

        agent = SubconsciousAgent(
            memory_store=mem_store,
            reflection_service=ref_service,
            graph_db=mock_graph_db,
        )
        agent.state_service.current_state.last_user_interaction = time.time() - 301

        # Simulate a system.tick event manually
        await agent._on_system_tick({"uptime": 100})
        # P1-1: consolidation is now dispatched, not awaited inline by
        # _on_system_tick - await the retained task to observe its result.
        await agent._consolidation_task

        # Verify graph write was attempted
        mock_graph_db.create_triplet.assert_called_once()
        args, _kwargs = mock_graph_db.create_triplet.call_args
        assert args[0] == "User"
        assert args[1] == "LIKES"
        assert args[2] == "Python"
    finally:
        if mem_store is not None:
            await mem_store.close()
        await store.close()
        Config.TESTING_CONSOLIDATION_BYPASS_SILENCE = orig_bypass


@pytest.mark.asyncio
async def test_consecutive_user_messages_are_never_attributed_to_the_wrong_speaker(
    mock_graph_db,
):
    """Issue #174 claimed that a burst of consecutive user messages before a
    single assistant reply makes the consolidation loop "misidentify message
    roles". Traced the actual pairing logic in `_on_system_tick`: it checks
    `chrono_episodes[i + 1].get("role") == "assistant"` explicitly before
    pairing, rather than assuming alternating roles by index parity - so a
    message's `speaker` field always comes from that message's own recorded
    role, never from its position. This test proves that directly with a
    three-user-messages-then-one-reply burst, the exact scenario the issue
    describes. (The narrower, real observation - that only the last of the
    three gets the assistant's reply attached, not all three - is a
    defensible choice: attaching one reply to three separate reflection
    episodes would triple-count a single exchange's relationship_delta and
    fact extraction, arguably worse than the current behavior.)
    """
    mock_memory_store = MagicMock()
    # DESC order (most-recent-first), matching get_recent_unconsolidated_episodes's
    # real ORDER BY timestamp DESC.
    mock_memory_store.get_recent_unconsolidated_episodes = AsyncMock(
        return_value=[
            {"id": "4", "role": "assistant", "content": "Got it, on all three!"},
            {"id": "3", "role": "user", "content": "and dinner at 8"},
            {"id": "2", "role": "user", "content": "also pick up the mail"},
            {"id": "1", "role": "user", "content": "remind me to call mom"},
        ]
    )
    mock_memory_store.mark_episodes_consolidated = AsyncMock()

    mock_reflection_service = MagicMock()
    mock_reflection_service.trigger_reflection = AsyncMock(return_value=None)

    agent = SubconsciousAgent(
        memory_store=mock_memory_store,
        reflection_service=mock_reflection_service,
        graph_db=mock_graph_db,
    )
    agent.state_service.current_state.last_user_interaction = time.time() - 301
    agent.engine.evaluate_and_think = AsyncMock(return_value=None)

    await agent._on_system_tick({"uptime": 100})
    await agent._consolidation_task  # P1-1: dispatched, not inline - see above

    mock_reflection_service.trigger_reflection.assert_awaited_once()
    (episodes,), _ = mock_reflection_service.trigger_reflection.call_args

    by_id = {ep["id"]: ep for ep in episodes}
    # Every episode's speaker must match who actually sent that message - the
    # bug under test would show up as a "user" id carrying speaker="assistant"
    # or vice versa.
    assert by_id["1"]["speaker"] == "user"
    assert by_id["1"]["event"] == "remind me to call mom"
    assert by_id["2"]["speaker"] == "user"
    assert by_id["2"]["event"] == "also pick up the mail"
    assert by_id["3"]["speaker"] == "user"
    assert by_id["3"]["event"] == "and dinner at 8"
    # Only the message immediately preceding the reply gets it attached.
    assert by_id["1"]["response"] == ""
    assert by_id["2"]["response"] == ""
    assert by_id["3"]["response"] == "Got it, on all three!"


# ---------------------------------------------------------------------------
# #223: acknowledge consolidation only after the episodic summary is saved
# ---------------------------------------------------------------------------

_ROWS = [
    # DESC order, as get_recent_unconsolidated_episodes returns them.
    {"id": "m4", "role": "assistant", "content": "Good luck on Friday!"},
    {"id": "m3", "role": "user", "content": "my exam is on Friday"},
    {"id": "m2", "role": "assistant", "content": "Tea is lovely."},
    {"id": "m1", "role": "user", "content": "I had tea this morning"},
]


class _FakeLLM:
    """Answers the fact and persona prompts with empty JSON and the
    episodic summary prompt with `summary` (or raises it)."""

    def __init__(self, summary="We talked about tea and Friday's exam."):
        self.summary = summary
        self.summary_calls = 0

    async def generate(self, prompt, **_kwargs):
        if "Consolidate the following" in prompt:
            self.summary_calls += 1
            if isinstance(self.summary, BaseException):
                raise self.summary
            return self.summary
        return "[]" if "Extract" in prompt else "{}"


class _FakeEpisodicStore:
    """add_memory / find_memory_by_consolidation_key boundary."""

    def __init__(self, write_result=True, write_exc=None, lookup_exc=None):
        self.write_result = write_result
        self.write_exc = write_exc
        self.lookup_exc = lookup_exc
        self.saved: dict[str, str] = {}
        self.add_calls: list[dict] = []

    async def add_memory(self, **kwargs):
        self.add_calls.append(kwargs)
        if self.write_exc is not None:
            raise self.write_exc
        if self.write_result:
            key = kwargs["metadata"]["consolidation_key"]
            self.saved[key] = f"mem-{len(self.saved) + 1}"
        return self.write_result

    async def find_memory_by_consolidation_key(self, key):
        if self.lookup_exc is not None:
            raise self.lookup_exc
        return self.saved.get(key)


def _make_message_store(mark_results=(True,)):
    store = MagicMock()
    store.get_recent_unconsolidated_episodes = AsyncMock(return_value=list(_ROWS))
    store.mark_episodes_consolidated = AsyncMock(side_effect=list(mark_results))
    store.apply_actr_decay = AsyncMock()
    store.prune_expired_visual_screen_traces = AsyncMock()
    return store


def _make_agent(message_store, llm, episodic_store, graph_db):
    reflection = ReflectionService(
        llm_service=llm, graph_store=graph_db, pg_vector=episodic_store
    )
    reflection.graph.decay_relationships = AsyncMock()
    agent = SubconsciousAgent(
        memory_store=message_store,
        reflection_service=reflection,
        graph_db=graph_db,
    )
    return agent


@pytest.mark.parametrize(
    ("llm_summary", "store_kwargs", "expected_reason"),
    [
        ("A fine summary.", {"write_result": False}, "write_returned_false"),
        ("A fine summary.", {"write_exc": OSError("disk full")}, "error:OSError"),
        ("   ", {}, "blank_summary"),
        (
            "A fine summary.",
            {"lookup_exc": OSError("db down")},
            "error:OSError",
        ),
    ],
    ids=["false-write", "raised-io", "blank-summary", "lookup-failure"],
)
@pytest.mark.asyncio
async def test_failed_episodic_write_leaves_rows_retryable(
    mock_graph_db, llm_summary, store_kwargs, expected_reason
):
    message_store = _make_message_store()
    episodic = _FakeEpisodicStore(**store_kwargs)
    agent = _make_agent(message_store, _FakeLLM(llm_summary), episodic, mock_graph_db)

    reflection_episodes = None
    real_trigger = agent.reflection_service.trigger_reflection

    async def spy_trigger(episodes):
        nonlocal reflection_episodes
        reflection_episodes = episodes
        return await real_trigger(episodes)

    agent.reflection_service.trigger_reflection = spy_trigger
    await agent._run_consolidation_pass()

    message_store.mark_episodes_consolidated.assert_not_awaited()
    message_store.apply_actr_decay.assert_not_awaited()
    # Screen-trace expiry is independent of the episodic outcome.
    message_store.prune_expired_visual_screen_traces.assert_awaited_once()

    result = await agent.reflection_service._consolidate(reflection_episodes)
    assert result.status == EPISODIC_FAILED
    assert result.reason == expected_reason


@pytest.mark.asyncio
async def test_saved_summary_marks_and_decays_its_rows_once(mock_graph_db):
    message_store = _make_message_store()
    episodic = _FakeEpisodicStore()
    agent = _make_agent(message_store, _FakeLLM(), episodic, mock_graph_db)

    await agent._run_consolidation_pass()

    assert len(episodic.add_calls) == 1
    metadata = episodic.add_calls[0]["metadata"]
    assert sorted(metadata["source_ids"]) == ["m1", "m2", "m3", "m4"]
    assert metadata["consolidation_key"] == consolidation_key_for(
        ["m1", "m2", "m3", "m4"]
    )
    (marked,), _ = message_store.mark_episodes_consolidated.call_args
    assert sorted(marked) == ["m1", "m2", "m3", "m4"]
    (decayed,), _ = message_store.apply_actr_decay.call_args
    assert sorted(decayed) == ["I had tea this morning", "my exam is on Friday"]
    message_store.prune_expired_visual_screen_traces.assert_awaited_once()


@pytest.mark.asyncio
async def test_retry_after_save_but_before_ack_does_not_duplicate(mock_graph_db):
    """The summary is saved but marking the rows fails. The next pass finds
    the earlier summary by its key: no second summary, and decay runs once,
    only after a mark that succeeded."""
    message_store = _make_message_store(mark_results=(False, True))
    episodic = _FakeEpisodicStore()
    llm = _FakeLLM()
    agent = _make_agent(message_store, llm, episodic, mock_graph_db)

    await agent._run_consolidation_pass()
    message_store.apply_actr_decay.assert_not_awaited()

    await agent._run_consolidation_pass()

    assert len(episodic.add_calls) == 1
    assert len(episodic.saved) == 1
    assert message_store.mark_episodes_consolidated.await_count == 2
    message_store.apply_actr_decay.assert_awaited_once()


@pytest.mark.asyncio
async def test_cancelled_reflection_acknowledges_nothing(mock_graph_db):
    message_store = _make_message_store()
    agent = _make_agent(message_store, _FakeLLM(), _FakeEpisodicStore(), mock_graph_db)

    async def never_finishes():
        await asyncio.Event().wait()

    async def cancelled_trigger(_episodes):
        task = asyncio.create_task(never_finishes())
        await asyncio.sleep(0)
        task.cancel()
        return task

    agent.reflection_service.trigger_reflection = cancelled_trigger
    await agent._run_consolidation_pass()

    message_store.mark_episodes_consolidated.assert_not_awaited()
    message_store.apply_actr_decay.assert_not_awaited()
    message_store.prune_expired_visual_screen_traces.assert_awaited_once()


@pytest.mark.asyncio
async def test_await_episodic_result_maps_outcomes():
    async def cancelled():
        await asyncio.Event().wait()

    task = asyncio.create_task(cancelled())
    await asyncio.sleep(0)
    task.cancel()
    assert (await await_episodic_result(task)).status == EPISODIC_CANCELLED

    done: asyncio.Future = asyncio.get_running_loop().create_future()
    done.set_result(None)  # throttled or disabled reflection
    assert (await await_episodic_result(done)).status == EPISODIC_SKIPPED
    assert (await await_episodic_result(None)).status == EPISODIC_SKIPPED


@pytest.mark.asyncio
async def test_ranking_that_keeps_some_rows_reports_them_separately(
    mock_graph_db,
):
    """The saliency ranking can leave rows out of the summary. The result
    names represented and skipped rows separately, and the agent marks the
    skipped ones only under its explicit policy."""
    llm = _FakeLLM()
    episodic = _FakeEpisodicStore()
    reflection = ReflectionService(
        llm_service=llm, graph_store=mock_graph_db, pg_vector=episodic
    )
    reflection.graph.decay_relationships = AsyncMock()
    calm = {"V": 0.0, "Ar": 0.0, "D": 0.5, "cortisol": 0.0}
    salient = {"V": 0.0, "Ar": 1.0, "D": 0.5, "cortisol": 1.0}
    result = await reflection._consolidate(
        [
            {
                "id": "m1",
                "source_ids": ["m1", "m2"],
                "content": "a",
                "emotion_vector": calm,
            },
            {
                "id": "m3",
                "source_ids": ["m3", "m4"],
                "content": "b",
                "emotion_vector": salient,
            },
        ]
    )
    assert result.status == EPISODIC_SAVED
    assert sorted(result.source_ids) == ["m3", "m4"]
    assert sorted(result.skipped_ids) == ["m1", "m2"]
    assert episodic.add_calls[0]["metadata"]["source_ids"] == ["m3", "m4"]

    for policy, expected in ((True, ["m1", "m2", "m3", "m4"]), (False, ["m3", "m4"])):
        message_store = _make_message_store()
        agent = SubconsciousAgent(
            memory_store=message_store,
            reflection_service=reflection,
            graph_db=mock_graph_db,
        )
        original = subconscious_module.ACK_SALIENCY_SKIPPED_ROWS
        subconscious_module.ACK_SALIENCY_SKIPPED_ROWS = policy
        try:
            await agent._acknowledge_consolidation(list(_ROWS), result)
        finally:
            subconscious_module.ACK_SALIENCY_SKIPPED_ROWS = original
        (marked,), _ = message_store.mark_episodes_consolidated.call_args
        assert sorted(marked) == expected


@pytest.mark.asyncio
async def test_skipped_episodic_write_is_not_acknowledged(mock_graph_db):
    message_store = _make_message_store()
    agent = SubconsciousAgent(
        memory_store=message_store,
        reflection_service=MagicMock(),
        graph_db=mock_graph_db,
    )
    await agent._acknowledge_consolidation(
        list(_ROWS),
        EpisodicWriteResult(
            EPISODIC_SKIPPED, source_ids=("m1", "m2"), reason="no_episodic_store"
        ),
    )
    message_store.mark_episodes_consolidated.assert_not_awaited()
    message_store.apply_actr_decay.assert_not_awaited()


@pytest.mark.asyncio
async def test_sqlite_store_finds_summary_by_consolidation_key(mock_graph_db):
    store = ConversationHistoryStore()
    await store.initialize()
    mem_store = MemoryStore(pool=store.pool, graph_db=mock_graph_db)
    try:
        async with store.pool.acquire() as conn:
            await conn.execute(
                "CREATE TABLE IF NOT EXISTS memories "
                "(id TEXT PRIMARY KEY, content TEXT, metadata TEXT)"
            )
            await conn.execute(
                "INSERT INTO memories (id, content, metadata) VALUES (?, ?, ?)",
                "mem-1",
                "We talked.",
                '{"consolidation_key": "episodic:v1:abc", "episode_count": 2}',
            )
        assert (
            await mem_store.find_memory_by_consolidation_key("episodic:v1:abc")
            == "mem-1"
        )
        assert (
            await mem_store.find_memory_by_consolidation_key("episodic:v1:zzz") is None
        )
    finally:
        await mem_store.close()
        await store.close()
