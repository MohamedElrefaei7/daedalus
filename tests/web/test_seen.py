"""What each agent is working from (commit 21b), and what choosing for Claude by hand left behind: nothing (commit 23f)."""

from __future__ import annotations

from dataclasses import replace

import pytest
from core_conftest import give
from fakes import Explodes, reply_chunks
from test_loop import UI, Runner, goal, make_loop, proj, pytest_out, turn  # noqa: F401  (proj is a fixture)
from test_panels import code_world
from web_helpers import TOKEN, action, client, idle_after_job, make_server, say, tab, text_of, until

from daedalus import toolset
from daedalus.app import acts, briefing, commands, workspace
from daedalus.core import activity, context
from daedalus.core.session import Session
from daedalus.terminal import agent as agents
from daedalus.terminal.config import Config
from daedalus.web import server

BEARER = {"authorization": f"Bearer {TOKEN}"}


def session(w) -> Session:
    return Session(w.registry, "alpha", ("beta",))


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


def test_claudes_files_in_its_app_are_what_it_read_with_the_refused_first(gworld) -> None:
    code_world(gworld)
    s = session(gworld)
    give("alpha", **{"src/scratch2/util/a.py": "it holds the helpers"})
    with activity.acting("claude", s):
        reader = context.Reader()
        briefing.in_the_app(s, reader)
        toolset.read_code(replace(s, deny_secrets=True), "src/top.py", reason="how the top works", reader=reader)
    context.log_refused("alpha", context.latest_window("alpha").id, "code", "config/.env", "read_code", False, None, "a secrets file")
    got = next(a for a in workspace.agents(s)["agents"] if a["slug"] == "claude")["from"]
    assert sorted(got["files"]) == ["src/scratch2/util/a.py", "src/top.py"]
    assert got["line"] == "Read 2 files, and 1 read was refused"
    assert [r["text"].split(":")[0] for r in got["rows"]] == ["Refused config/.env", "src/top.py", "src/scratch2/util/a.py"]
    assert "how the top works" in got["rows"][1]["text"]


# Choosing by hand is gone ------------------------------------------------------------------------------

@pytest.mark.parametrize("name", ["context_add", "context_rm", "context_use", "context_save", "context_clear", "context_delete", "context_pick", "context_undo"])
def test_no_action_chooses_for_claude(gworld, fake, name) -> None:
    """Break 4 target, with the two below."""
    with client(make_server(gworld, fake)) as c, tab(c) as (ws, _):
        done = action(ws, name, {"paths": ["src/top.py"]})
    assert not done["ok"] and f"no panel action '{name}'" in text_of([{"type": "notice", "html": done["html"]}])


def test_the_routes_messages_and_commands_that_chose_are_gone(gworld, fake) -> None:
    with client(make_server(gworld, fake)) as c, tab(c) as (ws, _):
        for path in ("/api/seen", "/api/context", "/api/pick"):
            assert c.get(path, headers=BEARER).status_code == 404, f"{path} still answers"
        ws.send_json({"v": 1, "type": "picker_ask", "id": "k1", "text": "the commands"})
        assert "unknown message type 'picker_ask'" in until(ws, "error")["message"]
    assert "/context" not in commands.names() and not [a for a in acts.ACTS if a.startswith("context")]
    page = "".join(f.read_text() for f in server.STATIC.iterdir() if f.suffix in (".html", ".js", ".css"))
    assert not [w for w in ("Claude sees", "context_add", "picker", "choosing", "chooser") if w in page]
