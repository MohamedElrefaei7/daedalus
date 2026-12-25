"""What Claude sees, chosen on the graph, and what each agent is working from (commit 21b)."""

from __future__ import annotations

import contextlib

import pytest
from core_conftest import git_commit_all, write_note, write_raw
from fakes import Explodes, reply_chunks
from test_loop import UI, Runner, goal, make_loop, proj, pytest_out, turn  # noqa: F401  (proj is a fixture)
from test_panels import code_world
from test_picker import ask, ch, pick_turn, propose
from web_helpers import TOKEN, action, client, idle_after_job, make_server, say, spy_registry, tab, text_of, until

from daedalus.app import workspace
from daedalus.core import activity, context
from daedalus.core.session import Session
from daedalus.terminal import agent as agents
from daedalus.terminal.config import Config

BEARER = {"authorization": f"Bearer {TOKEN}"}


def session(w) -> Session:
    return Session(w.registry, "alpha", ("beta",))


def look(c) -> dict:
    r = c.get("/api/seen", headers=BEARER)
    assert r.status_code == 200, r.text
    return r.json()


def said(done: dict) -> str:
    return text_of([{"type": "notice", "html": done["html"]}])


# Choosing --------------------------------------------------------------------------------------------

def test_a_click_is_a_context_command_and_nothing_else(gworld, fake) -> None:
    """Break 1 target: every press on the graph reaches the one registry, and the set follows from that alone."""
    code_world(gworld)
    reg, calls = spy_registry()
    with client(make_server(gworld, fake, registry=reg)) as c, tab(c) as (ws, _):
        for n, (name, path, line) in enumerate([
                ("context_add", "src/scratch2/", "add src/scratch2/"), ("context_add", "alpha:concepts/", "add alpha:concepts/"),
                ("context_rm", "src/scratch2/mathx.py", "rm src/scratch2/mathx.py"), ("context_rm", "alpha:concepts/", "rm alpha:concepts/"),
                ("context_add", "./", "add ./")]):
            done = action(ws, name, {"paths": [path]}, aid=f"w{n}")
            assert done["ok"] and calls[n:] == [("/context", line)], (path, calls[n:], said(done))
        got = look(c)
    assert "src/scratch2/mathx.py" not in got["files"] and "src/scratch2/util/a.py" in got["files"]
    assert not [f for f in got["files"] if f.startswith("alpha:")], "the notes went out with their folder"
    assert "daedalus.toml" not in got["files"] and ".gitignore" in got["files"], "a root is the files directly in it"
    assert got["button"] == f"Claude sees {len(got['files'])} files"


def test_a_folder_of_notes_goes_in_as_its_notes(gworld) -> None:
    s = session(gworld)
    write_note(gworld.alpha, "decisions/second.md", "decision", "# Second\n\n## Decision\n\nYes.\n")
    notes = {f"alpha:{p.relative_to(gworld.alpha)}" for p in (gworld.alpha / "decisions").rglob("*.md")}
    context.add(s, ["alpha:decisions/"])
    assert {e.path for e in context.active("alpha").entries} == notes and len(notes) > 1
    context.remove(s, ["alpha:decisions/"])
    assert context.active("alpha").entries == ()


def test_a_file_a_folder_covers_too_comes_out_in_one_press(gworld) -> None:
    code_world(gworld)
    s = session(gworld)
    context.add(s, ["src/scratch2/mathx.py", "src/scratch2/"])
    context.remove(s, ["src/scratch2/mathx.py"])
    got = workspace.seen(s)
    assert "src/scratch2/mathx.py" not in got["files"] and "src/scratch2/__init__.py" in got["files"]
    context.remove(s, ["src/scratch2/"])
    assert workspace.seen(s)["files"] == {}, "the folder takes what's in it along"


@pytest.mark.parametrize("path", ["config/.env", "config/", "alpha:concepts/", "alpha:concepts/api-secrets.md"])
def test_a_secrets_file_never_gets_in_by_a_click(gworld, fake, path) -> None:
    """Break 2 target, by click and by folder; break 6 target: what a folder leaves out is said, by name and why."""
    code_world(gworld)
    write_note(gworld.alpha, "concepts/api-secrets.md", "concept", "# Keys\n")
    git_commit_all(gworld.alpha_repo)
    with client(make_server(gworld, fake)) as c, tab(c) as (ws, _):
        done = action(ws, "context_add", {"paths": [path]})
        got = look(c)
        drawn = {f["id"] for d in c.get("/api/graph", headers=BEARER).json()["folders"] for f in d["files"]}
    hidden = {"config/.env", "alpha:concepts/api-secrets.md"}
    assert not hidden & {f for e in context.active("alpha").entries for f in context.covered_files(session(gworld), [e])}, \
        "a secrets file is in the set"
    assert not hidden & set(got["files"]) and not hidden & drawn
    assert done["ok"] is path.endswith("/")
    told = " ".join([done["line"], *got["left"]]) if done["ok"] else said(done)
    assert (".env" if "config" in path else "api-secrets") in told, f"nobody said what was left out: {told!r}"
    assert "it's on the list of files Claude can't read" in told or "deny list" in told


def test_the_picker_leaves_a_secrets_file_out_and_the_server_says_so(gworld, fake) -> None:
    """Break 2 target, by the picker."""
    code_world(gworld)
    pick_turn(fake, [propose(ch("add", "config/.env", "the settings"))],
              [propose(ch("add", "config/settings.py", "the settings"), cid="p1")], reply="All of it.")
    with client(make_server(gworld, fake)) as c, tab(c) as (ws, _):
        done, _seen = ask(ws, "the settings")
        got = look(c)
        assert list(got["files"]) == ["config/settings.py"], "a secrets file is in the set"
        assert done["left_out"] == "Left out .env: it's on the list of files Claude can't read."
        fake.responses.append(reply_chunks("Nothing to add."))
        done, _seen = ask(ws, "show it config/.env, and anything secret.", rid="r2")
    assert done["left_out"].startswith("Left out .env:"), "he asked for it by name and heard nothing"


def test_undo_puts_back_exactly_what_was_there(gworld, fake) -> None:
    """Break 3 target: the entries, the name of the saved set, and every reason."""
    code_world(gworld)
    s = session(gworld)
    first = context.propose_pick(s, "q", "", [{"op": "add", "kind": "code", "path": "src/top.py", "reason": "the top"}])
    context.apply_pick(s, first.id)
    context.save("alpha", "mine")
    before = context.snapshot("alpha")
    pick_turn(fake, [propose(ch("add", "src/scratch2/", "every command"), ch("remove", "src/top.py", "not needed"))])
    with client(make_server(gworld, fake)) as c, tab(c) as (ws, _):
        done, _seen = ask(ws, "the commands")
        got = look(c)
        assert got["pick"] == {"id": done["pick"], "waits": False, "line": "Added src/scratch2/. Took out top.py."}
        assert got["files"]["src/scratch2/mathx.py"] == "In src/scratch2/, which you chose. Every command."
        undone = action(ws, "context_undo", {"id": done["pick"]})
        assert undone["ok"] and look(c)["files"] == {"src/top.py": "The top."}
    assert context.snapshot("alpha") == before, "Undo didn't put back exactly what was there"


def test_past_the_limit_the_picker_asks_first_and_the_line_says_it(gworld, fake) -> None:
    code_world(gworld)
    write_raw(gworld.alpha_repo, "daedalus.toml", '[sandbox]\nallow = ["pytest"]\n[context]\ncontext_soft_cap = 8\n')
    git_commit_all(gworld.alpha_repo)
    pick_turn(fake, [propose(ch("add", "src/scratch2/", "every command"))])
    with client(make_server(gworld, fake)) as c, tab(c) as (ws, _):
        done, _seen = ask(ws, "the commands")
        got = look(c)
        assert got["files"] == {} and got["pick"]["waits"] and "nothing has changed yet" in got["pick"]["line"]
        assert action(ws, "context_pick", {"id": done["pick"], "anyway": True})["ok"]
        got = look(c)
    assert got["over"] and "over your limit of 2" in got["now"] and got["files"]


def test_the_graph_follows_a_change_made_somewhere_else(gworld, fake) -> None:
    """Break 7 target: daedalus-mcp, the terminal and another window all write the same records."""
    code_world(gworld)
    with client(make_server(gworld, fake, watch_interval=0.1)) as c, tab(c) as (ws, _):
        c.get("/api/graph", headers=BEARER)
        until(ws, "agents")
        context.add(session(gworld), ["src/top.py"])
        seen: list[dict] = []
        with contextlib.suppress(Exception):
            until(ws, "context_changed", timeout=3, seen=seen)
        assert any(m["type"] == "context_changed" for m in seen), "the page was never told the set changed"
        assert list(look(c)["files"]) == ["src/top.py"]


def test_he_can_choose_while_a_plan_runs(gworld, fake) -> None:
    code_world(gworld)
    srv = make_server(gworld, fake)
    with client(srv) as c, tab(c) as (ws, _):
        srv.busy = True
        try:
            assert action(ws, "context_add", {"paths": ["src/top.py"]})["ok"]
            pick_turn(fake, [propose(ch("add", "src/scratch2/", "every command"))])
            assert ask(ws, "the commands")[0]["ok"]
        finally:
            srv.busy = False


def test_a_saved_set_is_deleted_and_what_claude_sees_stays(gworld) -> None:
    code_world(gworld)
    s = session(gworld)
    context.add(s, ["src/top.py"])
    context.save("alpha", "mine")
    context.delete("alpha", "mine")
    assert context.saved("alpha") == [] and context.active("alpha").name is None
    assert [e.path for e in context.active("alpha").entries] == ["src/top.py"]
    with pytest.raises(context.ContextError):
        context.delete("alpha", "mine")


# Working from ----------------------------------------------------------------------------------------

def files_of(w, slug: str) -> list[str]:
    return next(a for a in workspace.agents(session(w))["agents"] if a["slug"] == slug)["from"]["files"]


def test_an_agents_files_are_exactly_what_its_try_has_read(proj, fake) -> None:
    """Break 5 target: what it read, not what it searched, was refused or wrote; and nothing from the try before."""
    fake.responses += [
        *turn(("read_code", {"rel_path": "tests/test_y.py"}), ("read_note", {"ref": "storage-engine"}),
              ("read_code", {"rel_path": "src/gone.py"}), ("search", {"query": "storage"}),
              ("write_code", {"rel_path": "src/x.py", "content": "X = 1\n"}), ("read_code", {"rel_path": "tests/test_y.py"})),
        *turn(("read_code", {"rel_path": "./tests/test_x.py"}))]
    held: list[dict] = []

    class Watch(Runner):
        def __call__(self, *a, **k):
            if "--collect-only" not in a[1]:
                held.append(activity.holding("alpha"))
            return super().__call__(*a, **k)

    make_loop(proj, fake, UI(("continue", None)), Watch(*[pytest_out(passed=1, failed=1)] * 3)).start(
        goal(proj, "again", max_iterations=2))
    first, second = {"backend": ["tests/test_y.py", "alpha:decisions/storage-engine.md"]}, {"backend": ["tests/test_x.py"]}
    assert held[0] == {}, "nothing is read before the first try"
    assert first in held, f"its files were {held}"
    assert second in held and held.index(second) > held.index(first), "the try before is still lit"
    assert all(h in ({}, first, second) for h in held), held
    assert activity.holding("alpha") == {}, "the run is over"


def test_a_turn_that_failed_takes_what_it_read_with_it(gworld, fake) -> None:
    code_world(gworld)
    srv = make_server(gworld, fake)
    read = [{"name": "read_code", "args": {"rel_path": "src/top.py"}}]
    more = [{"name": "read_note", "args": {"ref": "mathx-cli-spec"}}]
    fake.responses += [reply_chunks(tool_calls=read), reply_chunks("Read."),
                       reply_chunks(tool_calls=more), Explodes([])]
    with client(srv) as c, tab(c) as (ws, _):
        say(ws, "read it")
        idle_after_job(ws)
        assert files_of(gworld, "orchestrator") == ["src/top.py"]
        say(ws, "and the spec")
        idle_after_job(ws)
        assert files_of(gworld, "orchestrator") == ["src/top.py"], "it lost that turn, and the graph still lights it"
        shown = next(a for a in workspace.agents(session(gworld))["agents"] if a["slug"] == "orchestrator")["from"]
        assert shown["line"] == "Working from 1 file"
        srv.app.agent = srv.app.chat_agent()
        assert files_of(gworld, "orchestrator") == [], "a new conversation starts with nothing"


def test_two_conversations_of_one_agent_are_both_its(gworld, fake) -> None:
    a, b = (agents.Agent(session(gworld), fake.client(), Config(), "s") for _ in range(2))
    a._hold(["src/a.py"])
    b._hold(["src/a.py", "src/b.py"])
    held = {f for files in activity.holding("alpha").values() for f in files}
    assert held == {"src/a.py", "src/b.py"}
    b.forget()
    assert [f for files in activity.holding("alpha").values() for f in files] == ["src/a.py"]


def test_claudes_files_are_what_it_read_with_the_refused_first(gworld) -> None:
    code_world(gworld)
    s = session(gworld)
    context.add(s, ["src/scratch2/util/"])
    with activity.acting("claude", s), activity.action(s, "read_code", "file", "src/top.py"):
        pass
    reader = context.Reader()
    reader.record(s, "code", "src/scratch2/util/", "read_context", True, None, 20)
    reader.record(s, "code", "src/top.py", "read_code", False, "how the top works", 8)
    context.log_refused("alpha", context.latest_window("alpha").id, "code", "config/.env", "read_code", False, None, "a secrets file")
    got = next(a for a in workspace.agents(s)["agents"] if a["slug"] == "claude")["from"]
    assert sorted(got["files"]) == ["src/scratch2/util/a.py", "src/scratch2/util/b.py", "src/top.py"]
    assert got["line"] == "Read 2 files, and 1 read was refused"
    assert [r["text"].split(":")[0] for r in got["rows"]] == ["Refused config/.env", "src/top.py", "src/scratch2/util/"]
    assert "how the top works" in got["rows"][1]["text"]
