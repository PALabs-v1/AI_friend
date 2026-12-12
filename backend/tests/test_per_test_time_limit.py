"""The per-test time limit in pytest.ini fails a frozen test instead of letting
it hold the CI job for hours (on Dec 11 one backend-test run sat in a single
test for about six hours before it was cancelled).
"""

import subprocess
import sys
import textwrap


def test_the_suite_runs_with_a_per_test_time_limit(pytestconfig):
    assert pytestconfig.pluginmanager.hasplugin("timeout"), (
        "pytest-timeout is not installed; add it with requirements-dev.txt"
    )
    limit = float(pytestconfig.getini("timeout"))
    # Long enough for the slowest real test on a slow runner (about 300s
    # under coverage), short enough that a hang fails within minutes.
    assert 300 < limit <= 900


def test_a_frozen_test_fails_on_the_limit_and_the_run_carries_on(tmp_path):
    # A config of its own, so the inner run uses a 2s limit and none of this
    # suite's conftest.
    (tmp_path / "pytest.ini").write_text("[pytest]\nasyncio_mode = auto\ntimeout = 2\n")
    (tmp_path / "test_frozen.py").write_text(
        textwrap.dedent(
            """
            import asyncio
            import threading


            async def test_awaits_forever():
                await asyncio.Event().wait()


            def test_waits_on_a_lock_forever():
                threading.Event().wait()


            def test_after_the_frozen_ones():
                assert True
            """
        )
    )
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            "-c",
            str(tmp_path / "pytest.ini"),
            "--rootdir",
            str(tmp_path),
            str(tmp_path / "test_frozen.py"),
        ],
        check=False,
        capture_output=True,
        text=True,
        timeout=120,
    )
    out = result.stdout + result.stderr
    assert result.returncode == 1, out
    assert "2 failed, 1 passed" in out, out
    assert "Timeout" in out, out
