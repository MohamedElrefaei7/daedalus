"""The watcher that brings in what other processes change (commit 14b), and that reading a page changes nothing."""

from __future__ import annotations

import sys
import time
from pathlib import Path

from core_conftest import git_commit_all, write_note, write_raw
from fakes import reply_chunks
from web_helpers import (TOKEN, action, client, idle_after_job, make_server, spy_registry, tab, text_of, until)

sys.path.insert(0, str(Path(__file__).parents[1] / "core"))
sys.path.insert(0, str(Path(__file__).parents[1] / "terminal"))

from daedalus.core import context  # noqa: E402

BEARER = {"authorization": f"Bearer {TOKEN}"}


def code_world(w):
    """alpha's checkout with a package to check and uncheck, a secret, an untracked file and an ignored one."""
    repo = w.alpha_repo
    write_raw(repo, "src/scratch2/__init__.py", "")
    write_raw(repo, "src/scratch2/mathx.py", "def add(a, b):\n    return a + b\n")
    write_raw(repo, "src/scratch2/util/a.py", "A = 1\n")
    write_raw(repo, "src/scratch2/util/b.py", "B = 2\n")
    write_raw(repo, "src/top.py", "TOP = 1\n")
    write_raw(repo, "config/.env", "TOKEN=hunter2\n")
    write_raw(repo, "config/settings.py", "DEBUG = False\n")
    write_raw(repo, ".gitignore", "*.log\n")
    write_note(w.alpha, "concepts/mathx-cli-spec.md", "concept", "# mathx CLI spec\n", related=["[[usgs-fetcher]]"],
               code=["src/scratch2/mathx.py"])
    git_commit_all(repo)
    write_raw(repo, "src/scratch2/new.py", "NEW = 1\n")  # untracked, not ignored
    write_raw(repo, "debug.log", "noise\n")  # ignored
    return w


# Changes from other processes --------------------------------------------------------------------------------

def test_plans_from_claude_reach_the_panel(gworld, fake) -> None:
    from test_plans import BODY, good, plan_world

    from daedalus.core import plans

    plan_world(gworld)
    srv = make_server(gworld, fake, watch_interval=0.05)
    with client(srv) as c, tab(c) as (ws, _):
        time.sleep(0.3)
        v1 = plans.submit(gworld.session, "claude", "mathx", good(), BODY, daily_cap=1.0).proposal
        m = until(ws, "plans_changed", timeout=5)
        assert m["pending"] == [v1.id]


def test_what_the_page_reads_never_changes_anything(gworld, fake) -> None:
    code_world(gworld)
    reg, calls = spy_registry()
    srv = make_server(gworld, fake, registry=reg)
    before = gworld.snapshot()
    with client(srv) as c:
        for path in ("/api/graph", "/api/note?ref=concepts/mathx-cli-spec", "/api/plan_cards",
                     "/api/transcript?agent=claude"):
            assert c.get(path, headers=BEARER).status_code == 200, path
            assert c.get(path).status_code == 401, path
    after = gworld.snapshot()
    assert calls == [] and after["digests"] == before["digests"] and after["heads"] == before["heads"]
