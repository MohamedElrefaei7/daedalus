"""The activity feed from every client, and in the browser (commit 17a): each tool of each client leaves a start and
an end, and a tab gets a snapshot, then every later event once."""

from __future__ import annotations

import asyncio
import contextvars
import json
import sys
import threading
from dataclasses import replace
from pathlib import Path

import pytest
from core_conftest import git, git_commit_all, write_note, write_raw
from fakes import reply_chunks
from test_loop import Runner, proj, pytest_out, turn  # noqa: F401  (proj is a fixture)
from test_planrun import RED, make_plan, plain, runner_for, statuses, task
from test_loop import UI
from web_helpers import client, idle_after_job, make_server, say, tab, until

sys.path.insert(0, str(Path(__file__).parents[1] / "mcp"))
sys.path.insert(0, str(Path(__file__).parents[1] / "core"))
from mcp_helpers import Mcp, write_state  # noqa: E402
from test_plans import BODY, good, plan_world  # noqa: E402

from daedalus import activity_cli, toolset  # noqa: E402
from daedalus.app import picker  # noqa: E402
from daedalus.core import activity, goals, items, messages, planruns  # noqa: E402
from daedalus.mcp_server import build_server  # noqa: E402
from daedalus.terminal.agent import PROFILES, Agent  # noqa: E402
from daedalus.terminal.config import Config  # noqa: E402

WHY = "the test reads it"
IDEA = "# Idea\n\nKeep it small.\n"
QUESTION = {"question": "Which cache?", "category": "dependency", "options": ["none", "redis"],
            "context_refs": ["[[usgs-fetcher]]"]}

# ★ One row per tool of every client: its arguments, then the action it must leave in the feed (kind, target kind,
# target). A tool with no row fails test_every_tool_of_every_client_is_recorded.
SHARED = {
    "get_scope": ({}, ("state", None, None)),
    "list_notes": ({"folder": "decisions"}, ("search", "folder", "alpha:decisions/")),
    "read_note": ({"ref": "storage-engine"}, ("read", "note", "alpha:decisions/storage-engine.md")),
    "search": ({"query": "storage"}, ("search", "folder", "alpha:")),
    "backlinks": ({"ref": "usgs-fetcher"}, ("search", "note", "usgs-fetcher")),
    "list_files": ({"subdir": "src"}, ("read", "folder", "src")),
    "read_code": ({"rel_path": "src/mathx.py"}, ("read", "file", "src/mathx.py")),
    "propose_note": ({"rel_path": "inbox/idea.md", "content": IDEA, "summary": "an idea"},
                     ("write", "note", "alpha:inbox/idea.md")),
    "find_precedent": ({"topic": "storage"}, ("search", "folder", "alpha:decisions/")),
}
CLAUDE = {
    **SHARED,
    "read_note": ({"ref": "storage-engine", "reason": WHY}, SHARED["read_note"][1]),
    "read_code": ({"rel_path": "src/mathx.py", "reason": WHY}, SHARED["read_code"][1]),
    "read_context": ({}, ("read", "folder", "alpha:")),
    "where_is": ({"query": "mathx"}, ("search", "folder", ".")),
    "submit_plan": ({"slug": "mathx", "frontmatter": {}, "body": BODY}, ("write", "plan", "mathx")),
    "revise_plan": ({"plan_ref": "ready", "frontmatter": {}, "body": BODY}, ("write", "plan", "ready")),
    "plan_status": ({"plan_ref": "ready"}, ("read", "plan", "ready")),
    "list_plans": ({}, ("read", "folder", "alpha:plans/")),
    "read_runs": ({}, ("read", "folder", "alpha:plans/")),
    "open_questions": ({}, ("read", None, None)),
    "suggest_answer": ({"id": "nope", "text": "SQLite"}, ("ask", "agent", "mohamed")),
}
CHAT = {
    **SHARED,
    "propose_edit": ({"rel_path": "CONTEXT.md", "content": "# New\n", "summary": "log"},
                     ("write", "note", "alpha:CONTEXT.md")),
    "propose_lesson": ({"rel_path": "x.md", "content": IDEA, "summary": "x"}, ("write", "note", "shared:inbox/x.md")),
    "ask_user": (QUESTION, ("ask", "agent", "mohamed")),
}
CONCEPT = ("---\ntype: concept\nstatus: draft\nrelated: [\"[[storage-engine]]\"]\nshared_refs: []\nproject_refs: []\n"
           "source: deepseek\n---\n# Rows\n\nOne row per reading.\n")
NOTES = {
    "write_note": ({"rel_path": "concepts/rows.md", "content": CONCEPT, "summary": "what a row is"},
                   ("write", "note", "alpha:concepts/rows.md")),
    "edit_note": ({"rel_path": "components/usgs-fetcher.md", "old": "# USGS fetcher", "new": "# USGS fetcher\n\nReads the feed.",
                   "summary": "x"},
                  ("write", "note", "alpha:components/usgs-fetcher.md")),
}
CODER = {
    **NOTES,
    **{k: v for k, v in SHARED.items()},
    "edit_code": ({"rel_path": "src/mathx.py", "old": "a + b", "new": "b + a"}, ("write", "file", "src/mathx.py")),
    "write_code": ({"rel_path": "src/new.py", "content": "X = 1\n"}, ("write", "file", "src/new.py")),
    "delete_code": ({"rel_path": "src/mathx.py"}, ("write", "file", "src/mathx.py")),
    "run": ({"argv": ["pytest", "-q"]}, ("run", "command", "pytest -q")),
    "ask": ({"to": "tests", "question": "What is it called?"}, ("ask", "agent", "tests")),
    "tell": ({"to": "tests", "text": "It's add()."}, ("ask", "agent", "tests")),
    "lint": ({}, ("lint", None, None)),
    "report_already_satisfied": ({"evidence": "it passes"}, ("state", None, None)),
}
ASKED = "00000000000000000000aq"  # the question the orchestrator's tools are about
ITEM = "00000000000000000000it"
UI_TOOLS = {
    **CHAT, **NOTES,
    "summarize": ({"item": ITEM, "headline": "Which database?", "why": "Backend waits for it."}, ("state", None, None)),
    "order": ({"items": [ITEM]}, ("state", None, None)),
    "act": ({"command": "lint", "args": {}}, ("state", "command", "lint")),
    "answer": ({"question": ASKED, "text": "SQLite", "basis": "[[storage-engine]]"}, ("answer", "agent", "backend")),
    "escalate": ({"questions": [ASKED], "title": "Which database", "headline": "Which database?", "why": "Backend waits for it."}, ("ask", "agent", "mohamed")),
    "save_for_claude": ({"question": ASKED, "why": "it planned this"}, ("ask", "agent", "claude")),
    "tell": ({"role": "tests", "text": "It's add()."}, ("ask", "agent", "tests")),
    "read_messages": ({}, ("read", None, None)),
    "brief": ({"text": "Two tasks."}, ("state", None, None)),
}
PICKER = {
    "where_is": ({"query": "mathx"}, ("search", "folder", ".")),
    "search_notes": ({"query": "storage"}, ("search", "folder", "alpha:")),
    "code_links": ({"note": "usgs-fetcher"}, ("read", "note", "usgs-fetcher")),
    "list_files": ({"glob": "src/*.py"}, ("search", "folder", ".")),
    "search_code": ({"pattern": "def add"}, ("search", "folder", ".")),
    "read_head": ({"path": "src/mathx.py"}, ("read", "file", "src/mathx.py")),
    "propose_context": ({"changes": [{"op": "add", "entry": "storage-engine", "reason": "why"}]},
                        ("write", None, None)),
}


def left(tool: str) -> dict:
    """The one action ``tool`` left, start and end, apart from the model calls around it (and, for act and
    read_context, what they read inside)."""
    evs = [e for e in activity.since(0, "alpha") if e["kind"] != "say"]
    starts, ends = [e for e in evs if e["phase"] == "start"], [e for e in evs if e["phase"] == "end"]
    assert starts, f"{tool} left nothing in the activity feed: it bypasses the recorded functions"
    assert sorted(e["span"] for e in starts) == sorted(e["span"] for e in ends), f"{tool}: a start with no end"
    if tool not in ("act", "read_context"):
        assert len(starts) == 1, f"{tool} left {[e['label'] for e in starts]}"
    return ends[-1]


def check(tool: str, agent: str, want: tuple) -> dict:
    e = left(tool)
    assert (e["kind"], e["target_kind"], e["target"]) == want, tool
    assert e["agent"] == agent, tool
    return e


@pytest.fixture
def pw(gworld):
    plan_world(gworld)
    write_raw(gworld.worktree, "src/mathx.py", "def add(a, b):\n    return a + b\n")
    git_commit_all(gworld.alpha_repo)
    with activity.mohamed():
        toolset.plans.submit(gworld.session, "claude", "ready", good(), BODY, daily_cap=1.0)
    return gworld


def alone(fn, *args):
    """In a context where nobody has said who is acting: only the client's own entry point can."""
    return contextvars.Context().run(fn, *args)


def test_every_tool_of_every_client_has_a_row() -> None:
    assert set(CLAUDE) == set(toolset.MCP_NAMES)
    assert set(CHAT) == set(PROFILES["chat"]) and set(UI_TOOLS) == set(PROFILES["ui"])
    assert set(CODER) == set(PROFILES["coder"])
    assert set(PICKER) == set(picker.SPECS)


@pytest.mark.parametrize("tool", list(CLAUDE))
def test_every_claude_tool_is_recorded(pw, tool) -> None:
    """Break 1 target, for daedalus-mcp."""
    server = Mcp(build_server(pw.registry_path, write_state(pw.root / "state.json", "alpha"), pw.root / "none.toml"),
                 pw.root / "state.json")
    args, want = CLAUDE[tool]

    async def go():
        async with server:
            return await server.call(tool, args)

    refused, _ = alone(asyncio.run, go())
    e = check(tool, "claude", want)
    assert (e["outcome"] == "ok") == (not refused) or tool in ("submit_plan", "revise_plan")
    (body,) = said(e["span"])
    assert body[0] == "tool" and body[1][0] in "✓✗•"


def said(span: str) -> list[tuple[str, str]]:
    with activity._reading() as con:
        return con.execute("SELECT t.role, t.body FROM transcript t JOIN events e ON e.id = t.event_id "
                           "WHERE e.span = ? ORDER BY t.id", (span,)).fetchall()


@pytest.mark.parametrize("profile, tool", [("chat", t) for t in CHAT] + [("coder", t) for t in CODER])
def test_every_deepseek_tool_is_recorded(pw, fake, profile, tool) -> None:
    """Break 1 target, for the terminal's two profiles."""
    args, want = (CHAT if profile == "chat" else CODER)[tool]
    s = pw.session if profile == "chat" else replace(pw.session, worktree=pw.worktree)
    fake.responses += [reply_chunks(tool_calls=[{"name": tool, "args": args}]), reply_chunks("done")]
    ag = Agent(s, fake.client(), Config(), "s", profile=profile, claims=True,
               place=messages.Place("alpha", "backend", "r1", 1) if profile == "coder" else None)
    alone(ag.turn, "go")
    e = check(tool, {"chat": "orchestrator", "coder": "backend"}[profile], want)
    assert [r for r, _ in said(e["span"])] == ["tool"]


@pytest.mark.parametrize("tool", list(PICKER))
def test_every_picker_tool_is_recorded(pw, fake, tool) -> None:
    args, want = PICKER[tool]
    srv = make_server(pw, fake)
    fake.responses += [reply_chunks(tool_calls=[{"name": tool, "args": args}]), reply_chunks("done")]
    ag = Agent(srv.app.session, srv.app.ds, Config(), "s", profile="picker", actor=picker.Picker(srv.app, "x"))
    alone(ag.turn, "go")
    check(tool, "picker", want)


@pytest.mark.parametrize("tool", list(UI_TOOLS))
def test_every_browser_tool_is_recorded(pw, fake, tool) -> None:
    args, want = UI_TOOLS[tool]
    srv = make_server(pw, fake)
    if tool in toolset.ORCHESTRATOR_NAMES:
        with activity.mohamed():
            m = messages.ask(pw.session, messages.Place("alpha", "backend", "r", 1), "orchestrator", "Which database?")
            if tool == "brief":
                planruns.create(plan_change_id="p", project="alpha", slug="s", version=1, branch="b", worktree_path="/w",
                                wt_slug="w", task_rows=[])
        args = json.loads(json.dumps(args).replace(ASKED, m.id).replace(ITEM, items.add("alpha", items.MERGE, "p").id))
    fake.responses += [reply_chunks(tool_calls=[{"name": tool, "args": args}]), reply_chunks("done")]
    alone(srv.app.ask, "go")
    check(tool, "orchestrator", want)


def test_a_card_act_asks_mohamed_and_a_free_act_shows_what_it_read(pw, fake) -> None:
    srv = make_server(pw, fake)
    fake.responses += [reply_chunks(tool_calls=[{"name": "act", "args": {"command": "wt_new", "args": {"slug": "x"}}}]),
                       reply_chunks(tool_calls=[{"name": "act", "args": {"command": "lint", "args": {}}}]),
                       reply_chunks("done")]
    alone(srv.app.ask, "one")
    alone(srv.app.ask, "two")
    got = [(e["kind"], e["target"]) for e in activity.since(0, "alpha") if e["phase"] == "start" and e["kind"] != "say"]
    assert got == [("ask", "mohamed"), ("state", "lint"), ("lint", "alpha:")]


def test_a_call_that_never_reached_a_tool_is_recorded_as_failed(pw, fake) -> None:
    fake.responses += [reply_chunks(tool_calls=[{"name": "read_note", "args": {"nope": 1}}]), reply_chunks("done")]
    alone(Agent(pw.session, fake.client(), Config(), "s").turn, "go")
    e = left("read_note")
    assert (e["kind"], e["outcome"], e["label"]) == ("state", "failed", "Tried read_note")


# The model's words, and the loop's place ------------------------------------------------------------

def test_the_transcript_has_what_mohamed_said_and_the_reply(pw, fake) -> None:
    srv = make_server(pw, fake)
    fake.responses += [reply_chunks("Two notes say so.")]
    srv.app.attached = None
    alone(lambda: srv.app.ask("[about: a plan]\nWhy?", said="Why?"))
    (start, _end) = activity.since(0, "alpha")
    assert (start["kind"], start["label"]) == ("say", "Thinking")
    assert said(start["span"]) == [("mohamed", "Why?"), ("agent", "Two notes say so.")]


def test_a_plan_run_is_its_agents_with_its_run_task_and_iteration(proj, fake) -> None:
    make_plan(proj, task("t1"))
    fake.responses += [*turn(("write_code", {"rel_path": "src/x.py", "content": "X = 1\n"}), done="t1 done")]
    runner = Runner(RED, RED, pytest_out(passed=2), pytest_out(passed=2))
    recorded = activity.recorded("run", lambda s, argv, *a, **k: ("command", " ".join(argv)))(runner)

    def slash_run():  # as /run does: Mohamed's command, and the agent's work inside it
        with activity.mohamed():
            return runner_for(proj, fake, UI(), recorded).run("mathx")

    run = alone(slash_run)
    assert statuses(run.id) == [("t1", "done", None)]
    evs = [e for e in activity.since(0, "alpha") if e["agent"] == "backend" and e["phase"] == "end"]
    assert {e["plan_run"] for e in evs} == {run.id}
    inside = [(e["kind"], e["target"]) for e in evs if e["iteration"] == 1]
    assert {e["task"] for e in evs if e["iteration"] == 1} == {"t1"}
    assert ("write", "src/x.py") in inside and ("say", None) in inside
    assert ("write", "alpha:logs/plan-mathx-v1-t1-01.md") in inside
    last = [e for e in activity.since(0, "alpha") if e["agent"] == "orchestrator"][-1]
    assert (last["kind"], last["task"], last["target"]) == ("run", None, " ".join(goals.SUITE_ARGV)), "the final suite is no agent's"
    (wrote,) = [e for e in evs if e["target"] == "src/x.py"]
    assert said(wrote["span"]) == [("tool", "✓ Wrote x.py\n+X = 1")]


# The browser ----------------------------------------------------------------------------------------

def did(w, target: str, project: str = "alpha", agent: str = "backend") -> None:
    with activity.acting(agent), activity.action(None, "read_code", "file", target, project=project):
        pass


def feed(ws, enough) -> list[dict]:
    """Activity messages until ``enough(events so far)``."""
    msgs: list[dict] = []
    while not enough([e for m in msgs for e in m["events"]]):
        msgs.append(until(ws, "activity"))
    return msgs


def targets(msgs) -> list[str]:
    return [e["target"] for m in msgs for e in m["events"] if e["phase"] == "start"]


def test_a_reconnected_tab_misses_nothing_and_repeats_nothing(gworld, fake) -> None:
    """Break 6 target. Events keep coming from other threads while tabs come and go; every tab's events, in the order
    it got them, are one unbroken run of ids from its snapshot's first."""
    srv = make_server(gworld, fake)
    for n in range(5):
        did(gworld, f"before{n}.py")
    stop = threading.Event()

    def busy() -> None:
        n = 0
        while not stop.is_set():
            did(gworld, f"during{n}.py")
            n += 1

    writer = threading.Thread(target=busy)
    with client(srv) as c:
        writer.start()
        try:
            for _ in range(3):
                with tab(c) as (ws, _hello):
                    msgs = feed(ws, lambda evs: len(evs) > activity.SNAPSHOT + 60)
                assert msgs[0]["snapshot"] and not any(m["snapshot"] for m in msgs[1:])
                ids = [e["id"] for m in msgs for e in m["events"]]
                assert ids == list(range(ids[0], ids[0] + len(ids))), "an event repeated or missing"
                assert msgs[-1]["last"] == ids[-1]
        finally:
            stop.set()
            writer.join()


def test_a_snapshot_has_the_open_spans(gworld, fake) -> None:
    srv = make_server(gworld, fake)
    with client(srv) as c, activity.acting("backend"):
        with activity.action(None, "read_code", "file", "long.py", project="alpha"):
            for n in range(activity.SNAPSHOT):
                with activity._set(activity._inside, False):
                    did(gworld, f"x{n}.py")
            with tab(c) as (ws, _):
                m = until(ws, "activity")
    assert [e["target"] for e in m["open"]] == ["long.py"] and len(m["events"]) == activity.SNAPSHOT
    assert "long.py" not in {e["target"] for e in m["events"]}


def test_another_projects_events_never_reach_this_page(gworld, fake) -> None:
    """Break 9 target. And switching projects gives the tab the new project's snapshot."""
    srv = make_server(gworld, fake)
    did(gworld, "theirs1.py", "beta")
    did(gworld, "ours1.py")
    with client(srv) as c, tab(c) as (ws, _):
        first = until(ws, "activity")
        did(gworld, "theirs2.py", "beta")
        did(gworld, "ours2.py")
        more = feed(ws, lambda evs: len(evs) >= 2)
        assert targets([first, *more]) == ["ours1.py", "ours2.py"] and {m["project"] for m in [first, *more]} == {"alpha"}
        ws.send_json({"v": 1, "type": "command", "line": "/vault beta"})
        switched = until(ws, lambda m: m["type"] == "activity" and m["project"] == "beta")
    assert switched["snapshot"] and targets([switched]) == ["theirs1.py", "theirs2.py"]


def test_the_page_is_told_when_the_feed_is_behind(gworld, fake) -> None:
    path = activity.activity_path()
    did(gworld, "a.py")
    srv = make_server(gworld, fake)
    with client(srv) as c, tab(c) as (ws, _):
        assert until(ws, "activity")["behind"] is False
        activity.close()
        path.chmod(0o400)
        did(gworld, "b.py")
        late = until(ws, "activity")
        path.chmod(0o600)
        caught_up = feed(ws, lambda evs: len(evs) >= 2)
    assert late["behind"] is True and late["events"] == []
    assert targets(caught_up) == ["b.py"] and caught_up[-1]["behind"] is False


def test_a_chat_turn_streams_as_the_orchestrators(gworld, fake) -> None:
    srv = make_server(gworld, fake)
    fake.responses += [reply_chunks(tool_calls=[{"name": "read_note", "args": {"ref": "storage-engine"}}]),
                       reply_chunks("Postgres.")]
    with client(srv) as c, tab(c) as (ws, _):
        seen: list[dict] = []
        say(ws, "which database?")
        idle_after_job(ws, seen)
        msgs = [m for m in seen if m["type"] == "activity"]
        msgs += feed(ws, lambda evs: len(evs) >= 6 - sum(len(m["events"]) for m in msgs))
    evs = [e for m in msgs for e in m["events"]]
    assert [e["label"] for e in evs if e["phase"] == "start"] == ["Thinking", "Reading the storage engine decision",
                                                                  "Thinking"]
    assert {e["agent"] for e in evs} == {"orchestrator"}


# daedalus activity ----------------------------------------------------------------------------------

def test_the_command_prints_sentences_and_follows(gworld) -> None:
    write_state(gworld.root / "state.json", "alpha")
    where = ["--registry", str(gworld.registry_path), "--state", str(gworld.root / "state.json")]
    did(gworld, "a.py")
    lines: list[str] = []
    looks = iter([lambda: did(gworld, "b.py"), lambda: None])

    def sleep(_s: float) -> None:
        step = next(looks, None)
        if step is None:
            raise KeyboardInterrupt
        step()

    assert activity_cli.main(["alpha", "--follow", *where], out=lines.append, sleep=sleep) == 0
    assert [ln.split(" ", 1)[1] for ln in lines] == ["backend · Reading a.py", "backend · Reading a.py: done",
                                                     "backend · Reading b.py", "backend · Reading b.py: done"]
    assert activity_cli.main(["nope", *where], out=lines.append) == 2
