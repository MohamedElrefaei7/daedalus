"""Plan-run reads close their queue connections (commit 14b, found by test_key_never_leaks). A connection that's
only committed, never closed, is finalized whenever the garbage collector gets to it, and its -shm and -wal files
vanish then: under a file walk, mid-test."""

from __future__ import annotations

import gc
import warnings

from daedalus.core import planruns


def test_plan_run_reads_close_their_connections(state_root) -> None:
    gc.collect()  # finalize what earlier tests in this process left behind, so only this test's reads are counted
    with warnings.catch_warnings(record=True) as seen:
        warnings.simplefilter("always", ResourceWarning)
        assert planruns.runs("alpha") == [] and planruns.latest("alpha") is None
        assert planruns.tasks("no-such-run") == []
        gc.collect()
    leaks = [str(w.message) for w in seen if issubclass(w.category, ResourceWarning)]
    assert leaks == [], leaks
