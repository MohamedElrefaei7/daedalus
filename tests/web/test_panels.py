"""Claude's set from the page (commit 14b), and the watcher that brings in what other processes change. ★ Every action is a slash command through the one registry: a spy on the registry sees each
one, and the change happens only through it."""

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


# Every action through the registry ------------------------------------------------------------------------

def test_each_panel_action_runs_its_command_through_the_registry(gworld, fake) -> None:
    """Break 1 target: the spy sees every action as its slash command; nothing changes without it."""
    code_world(gworld)
    reg, calls = spy_registry()
    srv = make_server(gworld, fake, registry=reg)
    with client(srv) as c, tab(c) as (ws, _):
        steps = [
            ("context_add", {"paths": ["src/scratch2/", "concepts/mathx-cli-spec"]},
             ("/context", "add src/scratch2/ concepts/mathx-cli-spec")),
            ("context_add", {"paths": ["alpha:concepts/mathx-cli-spec.md"], "with_code": True},
             ("/context", "add alpha:concepts/mathx-cli-spec.md --with-code")),
            ("context_save", {"name": "cli"}, ("/context", "save cli")),
            ("context_rm", {"paths": ["src/scratch2/__init__.py"]}, ("/context", "rm src/scratch2/__init__.py")),
            ("context_use", {"name": "cli"}, ("/context", "use cli")),
            ("context_delete", {"name": "cli"}, ("/context", "delete cli")),
            ("context_clear", {}, ("/context", "clear")),
        ]
        for n, (name, args, expected) in enumerate(steps):
            before = len(calls)
            done = action(ws, name, args, aid=f"a{n}")
            assert done["ok"], (name, done["html"])
            assert calls[before:] == [expected], (name, calls[before:])
            if name == "context_save":
                assert [s for s, _, _ in context.saved("alpha")] == ["cli"]
            if name == "context_rm":
                paths = [e.path for e in context.active("alpha").entries]
                assert "src/scratch2/" not in paths and "src/scratch2/mathx.py" in paths
            if name == "context_use":
                assert "src/scratch2/" in [e.path for e in context.active("alpha").entries]
        assert context.active("alpha").entries == ()
        # A hand-made action that isn't one of the panel's runs nothing.
        bad = action(ws, "apply", {"id": "x"}, aid="b1")
        assert bad["ok"] is False and "no panel action 'apply'" in text_of([{"type": "notice", "html": bad["html"]}])
        flag = action(ws, "context_add", {"paths": ["--with-code"]}, aid="b2")
        assert flag["ok"] is False
        assert calls[-1] == ("/context", "clear"), "refused actions reached no command"
        # Commit 16b: the picker's change is applied by the command layer, and so is its Undo.
        fake.responses.append(reply_chunks("The spec.", tool_calls=[{"name": "propose_context", "args": {"changes": [
            {"op": "add", "entry": "mathx-cli-spec", "reason": "what the CLI must do"}]}}]))
        before = len(calls)
        ws.send_json({"v": 1, "type": "picker_ask", "id": "k1", "text": "the CLI spec"})
        done = until(ws, lambda m: m["type"] == "picker_done", timeout=20)
        assert calls[before:] == [("/context", f"pick {done['pick']}")]
        assert [e.path for e in context.active("alpha").entries] == ["alpha:concepts/mathx-cli-spec.md"]
        undo = action(ws, "context_undo", {"id": done["pick"]}, aid="u1")
        assert undo["ok"] and calls[before + 1:] == [("/context", f"undo {done['pick']}")]
        assert context.active("alpha").entries == ()
        bad = action(ws, "context_pick", {"id": done["pick"], "anyway": "yes"}, aid="u2")
        assert bad["ok"] is False and len(calls) == before + 2


# B2: unchecking inside a checked folder ---------------------------------------------------------------------

def test_unchecking_one_file_of_a_checked_folder_keeps_every_sibling(gworld, fake) -> None:
    """Break 11 target (the server side): one command, and the set stands for exactly the old files minus it."""
    code_world(gworld)
    s = gworld.session
    context.add(s, ["src/scratch2/", "src/top.py"])
    before = context.covered_files(s, context.active("alpha").entries)
    srv = make_server(gworld, fake)
    with client(srv) as c, tab(c) as (ws, _):
        done = action(ws, "context_rm", {"paths": ["src/scratch2/__init__.py"]})
    assert done["ok"], done["html"]
    entries = sorted(e.path for e in context.active("alpha").entries)
    assert entries == ["src/scratch2/mathx.py", "src/scratch2/util/", "src/top.py"]
    after = context.covered_files(s, context.active("alpha").entries)
    assert after == before - {"src/scratch2/__init__.py"}
    # Two levels down: each level is expanded, and only the one file leaves.
    context.clear("alpha")
    context.add(s, ["src/"])
    before = context.covered_files(s, context.active("alpha").entries)
    changed = context.remove(s, ["src/scratch2/util/a.py"])
    assert sorted(e.path for e in changed.active.entries) == [
        "src/scratch2/__init__.py", "src/scratch2/mathx.py", "src/scratch2/util/b.py", "src/top.py"]
    assert context.covered_files(s, changed.active.entries) == before - {"src/scratch2/util/a.py"}
    assert changed.expanded == ["src/scratch2/util/a.py"]
    # A folder inside a checked folder.
    context.clear("alpha")
    context.add(s, ["src/"])
    changed = context.remove(s, ["src/scratch2/"])
    assert [e.path for e in changed.active.entries] == ["src/top.py"]


# B4: changes from other processes ---------------------------------------------------------------------------

def test_a_set_changed_in_another_process_reaches_the_page(gworld, fake) -> None:
    code_world(gworld)
    srv = make_server(gworld, fake, watch_interval=0.05)
    with client(srv) as c, tab(c) as (ws, _):
        time.sleep(0.3)  # the watcher's first look
        context.add(gworld.session, ["src/top.py"])  # what the REPL would do
        assert until(ws, "context_changed", timeout=5)["project"] == "alpha"


def test_plans_from_claude_reach_the_panel(gworld, fake) -> None:
    from test_plans import BODY, good, plan_world

    from daedalus.core import plans

    plan_world(gworld)
    srv = make_server(gworld, fake, watch_interval=0.05)
    with client(srv) as c, tab(c) as (ws, _):
        time.sleep(0.3)
        v1 = plans.submit(gworld.session, "claude", "mathx", good(), BODY, session_cap_usd=1.0).proposal
        m = until(ws, "plans_changed", timeout=5)
        assert m["pending"] == [v1.id]


def test_a_command_from_the_chat_updates_the_panel_at_once(gworld, fake) -> None:
    code_world(gworld)
    srv = make_server(gworld, fake, watch_interval=3600)  # no watcher: the job's own check sends it
    with client(srv) as c, tab(c) as (ws, _):
        time.sleep(0.2)
        ws.send_json({"v": 1, "type": "command", "line": "/context add src/top.py"})
        seen: list = []
        idle_after_job(ws, seen)
        assert any(m["type"] == "context_changed" for m in seen) or until(ws, "context_changed", timeout=5)


def test_what_the_page_reads_never_changes_anything(gworld, fake) -> None:
    code_world(gworld)
    reg, calls = spy_registry()
    srv = make_server(gworld, fake, registry=reg)
    before = gworld.snapshot()
    with client(srv) as c:
        for path in ("/api/graph", "/api/seen", "/api/note?ref=concepts/mathx-cli-spec", "/api/plan_cards",
                     "/api/transcript?agent=claude"):
            assert c.get(path, headers=BEARER).status_code == 200, path
            assert c.get(path).status_code == 401, path
    after = gworld.snapshot()
    assert calls == [] and after["digests"] == before["digests"] and after["heads"] == before["heads"]
