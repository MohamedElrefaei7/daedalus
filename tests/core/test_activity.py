"""The activity feed's file (commit 17a): what's stored, what never is, and that it can't stop an agent."""

from __future__ import annotations

import contextvars
import os
import sqlite3
import stat
import subprocess
import sys
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from conftest import give, write_raw

from daedalus import toolset
from daedalus.app import briefing, describe
from daedalus.core import activity, context, lint, policy, tools
from daedalus.core.policy import PolicyError

SECRET = "TOKEN=hunter2-do-not-store"


def rows(sql: str = "SELECT * FROM events ORDER BY id") -> list[tuple]:
    with activity._reading() as con:
        return [] if con is None else con.execute(sql).fetchall()


def events(project: str = "alpha") -> list[dict]:
    return activity.since(0, project)


def pairs(project: str = "alpha") -> list[tuple]:
    """Each finished action: (kind, target, outcome), with its start checked."""
    out = []
    got = events(project)
    for e in got:
        if e["phase"] == "end":
            start = next(s for s in got if s["span"] == e["span"] and s["phase"] == "start")
            assert start["id"] < e["id"] and start["outcome"] is None
            out.append((e["kind"], e["target"], e["outcome"]))
    return out


def everything_stored() -> str:
    return repr(rows()) + repr(rows("SELECT * FROM transcript"))


def coder(w):
    return replace(w.session, worktree=w.worktree)


# What an action records -----------------------------------------------------------------------------

def test_a_read_is_a_start_and_an_end_in_a_private_file(world) -> None:
    with activity.acting("coder", world.session, plan_run="r1", task="t1", iteration=2):
        tools.read_note(world.session, "storage-engine")
    start, end = events()
    assert start["span"] == end["span"] and (start["phase"], end["phase"]) == ("start", "end")
    assert (start["kind"], start["target_kind"], start["target"]) == ("read", "note",
                                                                      "alpha:decisions/storage-engine.md")
    assert start["label"] == "Reading the storage engine decision"
    assert (end["agent"], end["plan_run"], end["task"], end["iteration"], end["outcome"]) == ("coder", "r1", "t1", 2,
                                                                                              "ok")
    assert len(end["at"]) == len("2026-12-24T10:00:00.000Z") and end["at"].endswith("Z")
    assert stat.S_IMODE(os.stat(activity.activity_path()).st_mode) == 0o600
    assert activity.open_spans("alpha") == []


def test_the_start_is_written_before_the_action(world) -> None:
    with activity.acting("coder", world.session), activity.action(world.session, "read_code", "file", "src/a.py"):
        (open_,) = activity.open_spans("alpha")
        assert (open_["phase"], open_["target"]) == ("start", "src/a.py")
    assert activity.open_spans("alpha") == []


def test_an_action_that_raises_still_ends(world) -> None:
    """Break 2 target: every start gets its end, whatever the action raised."""
    with activity.acting("coder", world.session):
        for error in (RuntimeError("boom"), KeyboardInterrupt()):
            with pytest.raises(type(error)), activity.action(world.session, "read_code", "file", "src/a.py"):
                raise error
        with pytest.raises(PolicyError):
            tools.write_code(coder(world), "vault/x.md", "no")
    assert pairs() == [("read", "src/a.py", "failed"), ("read", "src/a.py", "failed"),
                       ("write", "vault/x.md", "refused")]
    assert activity.open_spans("alpha") == []


def test_one_tool_is_one_action_and_the_briefing_shows_its_files(gworld) -> None:
    s = replace(gworld.session, deny_secrets=True)
    give("alpha", **{"alpha:decisions/storage-engine.md": "how it's kept"})
    with activity.acting("claude", s):
        toolset.find_precedent(s, "storage")  # reads notes on the way: one action, on the folder searched
        briefing.in_the_app(s, context.Reader())
    assert pairs() == [("search", "alpha:decisions/", "ok"), ("read", "alpha:decisions/storage-engine.md", "ok"),
                       ("read", "alpha:", "ok")]


def test_a_search_records_the_folder_never_its_hits(gworld) -> None:
    with activity.acting("coder", gworld.session):
        assert tools.search(gworld.session, "storage")
    assert pairs() == [("search", "alpha:", "ok")]
    assert events()[0]["label"] == "Searching the notes for “storage”"


# Who ------------------------------------------------------------------------------------------------

def test_no_agent_set_says_unknown(world) -> None:
    """Break 8 target (with core_conftest.state_root, which fails any browser or MCP test that leaves one)."""
    contextvars.Context().run(tools.read_note, world.session, "storage-engine")
    assert {e["agent"] for e in events()} == {"unknown"}


def test_mohameds_own_work_isnt_an_agents_but_an_agents_commands_are(world) -> None:
    with activity.mohamed():
        tools.read_note(world.session, "storage-engine")
        assert events() == []
        with activity.acting("orchestrator", world.session), activity.mohamed():  # act runs one of his commands
            lint.lint(world.registry, "alpha")
    assert {(e["agent"], e["kind"]) for e in events()} == {("orchestrator", "lint")}


# What is never stored -------------------------------------------------------------------------------

def test_a_secrets_files_contents_are_never_stored(gworld) -> None:
    """Break 3 target. Claude is refused: the event has the path and the refusal, and no transcript. DeepSeek may read
    its own worktree's file, and still nothing of it is kept."""
    write_raw(gworld.alpha_repo, "config/.env", SECRET + "\n")
    write_raw(gworld.worktree, "config/.env", SECRET + "\n")
    claude = replace(gworld.session, deny_secrets=True)
    with activity.acting("claude", claude), activity.tool_call() as calls:
        with pytest.raises(PolicyError):
            toolset.read_code(claude, "config/.env", reason="why", reader=context.Reader())
        activity.result(calls, claude, "read_code", "✗ Read .env: failed\n" + SECRET, False)
    with activity.acting("coder", coder(gworld)), activity.tool_call() as calls:
        toolset.read_code(coder(gworld), "config/.env")
        args = {"rel_path": "config/.env", "old": SECRET, "new": "TOKEN=x"}
        toolset.edit_code(coder(gworld), **args)
        activity.result(calls, coder(gworld), "edit_code", describe.tool_result("edit_code", args, True, {}, ""), True)
    assert pairs() == [("read", "config/.env", "refused"), ("read", "config/.env", "ok"),
                       ("write", "config/.env", "ok")]
    assert rows("SELECT * FROM transcript") == []
    assert "hunter2" not in everything_stored()


def test_an_ordinary_files_contents_never_reach_events(gworld) -> None:
    write_raw(gworld.worktree, "src/a.py", "PRIVATE_BODY = 1\n")
    with activity.acting("coder", coder(gworld)):
        toolset.read_code(coder(gworld), "src/a.py")
        toolset.write_code(coder(gworld), "src/b.py", "PRIVATE_BODY = 2\n")
    assert len(events()) == 4 and "PRIVATE_BODY" not in repr(rows())


@pytest.mark.parametrize("given", ["{wt}/src/a.py", "{repo}/src/a.py", "/etc/passwd", "~/x.py", "../../x.py",
                                   "src/../../x.py"])
def test_no_absolute_path_is_stored(gworld, given) -> None:
    """Break 5 target: whatever path the model sends, the target is relative or named as outside."""
    s = coder(gworld)
    path = given.format(wt=gworld.worktree, repo=gworld.alpha_repo)
    with activity.acting("coder", s), activity.tool_call() as calls:
        for call in (lambda: toolset.read_code(s, path), lambda: toolset.read_note(s, path),
                     lambda: toolset.read_note(s, f"alpha:{path}"), lambda: toolset.write_code(s, path, "x\n"),
                     lambda: toolset.list_files(s, path), lambda: toolset.runner.run(s, ["pytest", path], s.worktree)):
            try:
                call()
            except Exception as e:  # noqa: BLE001 - refused or not, what's stored is the point
                activity.result(calls, s, "x", f"failed: {toolset.error_text(e) or e}", False)
    stored = rows("SELECT target, label FROM events")
    assert len(stored) == 12
    for target, label in stored:
        assert target == activity.OUTSIDE or not target.rpartition(":")[2].startswith(("/", "~")), target
        for text in (target, label):
            assert str(gworld.root) not in text and "/etc/" not in text
    assert str(gworld.root) not in everything_stored()


def test_a_cut_transcript_body_says_so(world) -> None:
    """Break 7 target."""
    with activity.acting("coder", world.session), activity.action(world.session, "say") as span:
        span.say("agent", "a" * activity.BODY_MAX)
        span.say("agent", "b" * (activity.BODY_MAX + 1))
    whole, cut = [b for (b,) in rows("SELECT body FROM transcript ORDER BY id")]
    assert whole == "a" * activity.BODY_MAX
    assert len(cut) == activity.BODY_MAX and cut.endswith("\n[cut: this is the start of 4,001 characters]")


# The feed never stops an agent ----------------------------------------------------------------------

def test_the_feed_never_stops_an_agent(world) -> None:
    """Break 4 target: the activity file is read-only. Every action carries on, the feed says it's behind, and what
    it missed arrives, in order, once it can write again."""
    s = world.session
    path = activity.activity_path()
    with activity.acting("coder", s):
        tools.read_note(s, "storage-engine")
        activity.close()
        for f in (path, *path.parent.glob("activity.sqlite-*")):
            f.chmod(0o400)
        assert tools.read_note(s, "usgs-fetcher").body
        assert tools.search(s, "storage")
        assert "readonly" in activity.behind() or "denied" in activity.behind()
        assert len(events()) == 2
        for f in (path, *path.parent.glob("activity.sqlite-*")):
            f.chmod(0o600)
        assert activity.behind() is None
    assert [k for k, _, _ in pairs()] == ["read", "read", "search"]


def test_a_row_that_cant_be_stored_doesnt_hold_up_the_rest(world) -> None:
    with activity.acting("coder", world.session):
        activity._write(lambda con: con.execute("INSERT INTO events (span) VALUES (NULL)"))
        tools.read_note(world.session, "storage-engine")
    assert activity.behind() is None and len(pairs()) == 1


# Startup --------------------------------------------------------------------------------------------

DIES = """
import os, sys
from pathlib import Path
from daedalus.core import activity, queue
queue.STATE_ROOT = Path(sys.argv[1])
with activity.acting("coder"), activity.action(None, "read_code", "file", "src/a.py", project="alpha"):
    os._exit(9)
"""


def test_startup_ends_what_a_dead_process_left_open(world, state_root) -> None:
    subprocess.run([sys.executable, "-c", DIES, str(state_root)], check=False)
    with activity.acting("orchestrator", world.session), activity.action(world.session, "read_code", "file", "b.py"):
        assert len(activity.open_spans("alpha")) == 2
        activity.startup()
        assert [e["target"] for e in activity.open_spans("alpha")] == ["b.py"], "a live process keeps its own"
    assert pairs() == [("read", "src/a.py", "failed"), ("read", "b.py", "ok")]


def test_startup_keeps_thirty_days(world) -> None:
    with activity.acting("coder", world.session):
        for _ in range(2):
            with activity.action(world.session, "say") as span:
                span.say("agent", "hello")
    old = (datetime.now(timezone.utc) - timedelta(days=31)).isoformat(timespec="milliseconds")
    con = sqlite3.connect(activity.activity_path())
    con.execute("UPDATE events SET at = ? WHERE id <= 2", (old,))
    con.commit()
    con.close()
    with activity.acting("coder", world.session), activity.action(world.session, "say"):
        pass
    assert len(events()) == 6, "never pruned during a run"
    activity.startup()
    assert [e["id"] for e in events()] == [3, 4, 5, 6] and len(rows("SELECT * FROM transcript")) == 1


# The words ------------------------------------------------------------------------------------------

def test_every_action_has_a_kind_and_a_sentence() -> None:
    assert set(activity.ACTIONS) == set(describe.DOING)
    assert set(activity.ACTIONS.values()) <= set(activity.KINDS)
    for name in activity.ACTIONS:
        assert describe.doing(name, "alpha:concepts/search-contract.md", "something")
    assert describe.doing("read_note", "alpha:concepts/search-contract.md") == "Reading the search contract concept"
    assert describe.doing("read_note", "alpha:CONTEXT.md") == "Reading CONTEXT.md"
    assert policy.secret_match("config/.env") is not None


def test_a_new_kind_is_a_row_not_a_new_table(world, monkeypatch) -> None:
    with activity.acting("coder", world.session), activity.action(world.session, "say"):
        pass
    ddl = rows("SELECT sql FROM sqlite_master ORDER BY name")
    activity.close()
    monkeypatch.setitem(activity._REFERENCE, "event_kinds", (*activity.KINDS, "merge"))
    monkeypatch.setitem(activity.ACTIONS, "say", "merge")
    with activity.acting("coder", world.session), activity.action(world.session, "say"):
        pass
    assert events()[-1]["kind"] == "merge" and rows("SELECT sql FROM sqlite_master ORDER BY name") == ddl


@pytest.fixture(scope="module")
def before_any_test_started() -> Path:
    from daedalus.core import queue

    return queue.STATE_ROOT


def test_a_module_wide_fixture_never_sees_the_real_state(before_any_test_started) -> None:
    assert before_any_test_started != Path("~/.local/state/daedalus").expanduser()
    assert "daedalus-tests-" in before_any_test_started.name
