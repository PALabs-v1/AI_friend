"""#311 regressions: SQL edges from prose, path-prefix audit scoping, chunk
joining, and bounded IN lists."""

from __future__ import annotations

import sqlite3

from tools.repo_intel import audit, batch, structure, workflow


def _storage_edges(src: str) -> set[tuple[str, str]]:
    ex = structure.extract_python("pkg/mod.py", src)
    return {
        (e.kind, e.dst)
        for e in ex.edges
        if e.kind in ("READS_STORAGE", "WRITES_STORAGE")
    }


def test_real_sql_strings_still_produce_storage_edges():
    src = (
        "def f(conn):\n"
        "    conn.execute('SELECT id FROM memories WHERE user_id = ?')\n"
        "    conn.execute('''\n"
        "        -- bump recall\n"
        "        UPDATE memories SET recall_count = recall_count + 1''')\n"
        "    conn.execute('INSERT INTO messages (id) VALUES (?)')\n"
    )
    assert _storage_edges(src) == {
        ("READS_STORAGE", "table:memories"),
        ("WRITES_STORAGE", "table:memories"),
        ("WRITES_STORAGE", "table:messages"),
    }


def test_sql_after_a_leading_block_comment_still_produces_edges():
    src = (
        "def f(conn):\n"
        "    conn.execute('/* trace */ SELECT id FROM users')\n"
        "    conn.execute('''\n"
        "        /* bump recall,\n"
        "           across lines */\n"
        "        -- and a line comment\n"
        "        UPDATE memories SET recall_count = 1''')\n"
        "    note = '/* tip */ users can select a voice from settings'\n"
    )
    assert _storage_edges(src) == {
        ("READS_STORAGE", "table:users"),
        ("WRITES_STORAGE", "table:memories"),
    }


def test_prose_and_docstrings_mentioning_sql_words_produce_no_edges():
    src = (
        '"""Module notes: we SELECT the best rows FROM candidates and UPDATE scores."""\n'
        "def f():\n"
        '    """Pick a SELECT-ed memory FROM the pool, then update caches."""\n'
        "    msg = 'Users can select a voice from settings and update profiles'\n"
        "    log = 'please SELECT one option FROM the list below'\n"
        "    return msg, log\n"
    )
    assert _storage_edges(src) == set()


def test_audit_scopes_by_path_prefix_not_substring():
    assert audit._is_prod("backend/app/devtools/probe.py")
    assert audit._is_prod("backend/app/contests/score.py")
    assert audit._is_prod("backend/app/docs_index.py")
    assert not audit._is_prod("tools/repo_intel/audit.py")
    assert not audit._is_prod("backend/tests/test_x.py")
    assert not audit._is_prod("backend/app/agents/tests/helpers.py")
    assert not audit._is_prod("backend/evals/brainbench/runner.py")
    assert not audit._is_prod("backend/app/test_helpers.py")


def test_delivered_chunks_round_trip_without_doubled_newlines():
    data = b"".join(f"line {i} with some padding text\n".encode() for i in range(200))
    chunks = batch.chunks_of(data, 700)
    assert len(chunks) > 3
    every = {c.idx for c in chunks}
    assert batch._delivered_text(chunks, every) == data.decode()
    # A phrase spanning the boundary between two delivered chunks matches.
    boundary = chunks[1].data.splitlines()[-1] + b"\n" + chunks[2].data.splitlines()[0]
    assert boundary.decode() in batch._delivered_text(chunks, {1, 2})
    # Non-adjacent chunks are kept apart by a newline, never fused.
    gap = batch._delivered_text(chunks, {0, 2})
    assert gap == (chunks[0].data + b"\n" + chunks[2].data).decode()


def test_select_in_handles_more_ids_than_sqlite_allows_per_statement():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE files (id INTEGER PRIMARY KEY, path TEXT)")
    conn.executemany(
        "INSERT INTO files VALUES (?, ?)", [(i, f"f{i}.py") for i in range(2500)]
    )
    rows = workflow._select_in(
        conn, "SELECT id, path FROM files WHERE id IN ({})", list(range(2500))
    )
    assert len(rows) == 2500
    assert workflow._select_in(conn, "SELECT id FROM files WHERE id IN ({})", []) == []
