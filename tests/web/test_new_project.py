"""New project, from the page (commit 26b): what he's told before, only by his own press, and that a project with nothing in it can be planned for."""

from __future__ import annotations

import json

import pytest
from core_conftest import head
from fake_claude import FakeClaude, call
from test_planning_with_claude import child  # noqa: F401  (a fixture)
from web_helpers import TOKEN, action, client, make_server, tab, until

from daedalus.app import acts, versiontree, waiting, workspace
from daedalus.core import planning, schema
from daedalus.core.registry import load_registry
from daedalus.core.session import Session

BEARER = {"authorization": f"Bearer {TOKEN}"}
IDEA = "A atlas.\r\n  With “odd”  spacing\n/end\n\n"


def asks(w, **kw) -> dict:
    return {"name": "Atlas", "place": str(w.root / "code/Atlas"), "idea": IDEA, "frontend": False, **kw}


def atlas(w) -> Session:
    return Session(load_registry(w.registry_path), "Atlas")


def test_it_says_what_will_be_made_makes_it_and_opens_it(gworld, fake) -> None:
    before = head(gworld.alpha_repo)
    with client(make_server(gworld, fake)) as c, tab(c) as (ws, _):
        d = c.get("/api/newproject", params={"name": "Atlas", "place": asks(gworld)["place"], "idea": True, "frontend": True}, headers=BEARER).json()
        said = " ".join(d["makes"])
        assert not d["wrong"] and "code/Atlas" in said and "Frontend" in said and "no framework" in said and "Version control" in said
        assert not (gworld.root / "code").exists(), "looking made something"
        done = action(ws, "project_new", asks(gworld))
        assert done["ok"], done
        h = until(ws, lambda m: m["type"] == "hello" and m["project"] == "Atlas")
        assert h["role"] == "live" and {p["name"] for p in h["projects"]} == {"Atlas", "alpha", "beta", "gamma"}
    s = atlas(gworld)
    assert (s.active_vault / schema.IDEA).read_bytes() == IDEA.encode() and head(gworld.alpha_repo) == before
    assert {f["id"] for d in workspace.graph(s)["folders"] for f in d["files"] if not f["note"]} == {".gitignore", "daedalus.toml"}


def test_only_his_press_makes_one(gworld, fake) -> None:
    """No agent has it: a project is his to start."""
    assert "--at" not in acts.ACTS["new_project"].line({"name": "x", "repo": "/x"}), "an agent's card starts one from nothing"
    with client(make_server(gworld, fake)) as c:
        assert c.get("/api/newproject").status_code in (401, 403)
        assert c.post("/api/newproject", headers=BEARER).status_code in (403, 405)
        with tab(c) as (_, _), tab(c) as (second, h):
            assert h["role"] == "readonly"
            second.send_json({"v": 1, "type": "action", "id": "a1", "name": "project_new", "args": asks(gworld)})
            assert until(second, "error")
    assert not (gworld.root / "code").exists()


@pytest.mark.parametrize("change", [{"name": "alpha"}, {"name": "🎲"}, {"name": 3}, {"idea": None}, {"idea": "x" * 200_001}, {"frontend": "yes"}, {"place": "code"}, {"extra": 1}])
def test_the_server_looks_again_whatever_the_page_sent(gworld, fake, change) -> None:
    menu = gworld.registry_path.read_bytes()
    with client(make_server(gworld, fake)) as c, tab(c) as (ws, _):
        assert not action(ws, "project_new", {**asks(gworld), **change})["ok"]
    assert gworld.registry_path.read_bytes() == menu and not (gworld.root / "code").exists()


def test_a_place_with_something_in_it_is_said_by_name(gworld, fake) -> None:
    (gworld.root / "code/Atlas").mkdir(parents=True)
    (gworld.root / "code/Atlas/.notes").write_text("his")
    with client(make_server(gworld, fake)) as c, tab(c) as (ws, _):
        done = action(ws, "project_new", asks(gworld))
    assert not done["ok"] and "already has something in it (.notes)" in done["html"] and "/api" not in done["html"]


def test_every_page_of_an_empty_project_says_nothing_is_wrong(gworld, fake) -> None:
    with client(make_server(gworld, fake)) as c, tab(c) as (ws, _):
        action(ws, "project_new", asks(gworld))
        until(ws, lambda m: m["type"] == "hello" and m["project"] == "Atlas")
        plans_ = c.get("/api/plan_cards", headers=BEARER).json()
        assert not plans_["cards"] and plans_["talk_words"]["want"] == "What do you want to build?"
        assert [p["what"] for p in c.get("/api/versions", headers=BEARER).json()["tree"]["points"]] == ["start"]
    s = atlas(gworld)
    assert waiting.listed(s) == [] and versiontree.tree(s)["works"] == []


# The first plan --------------------------------------------------------------------------------------------------------------------

PY = {"red_test": ["tests/test_ask.py::test_ask"], "done_when": "pytest -q tests/test_ask.py", "max_iterations": 2, "budget_usd": 0.2}
FIRST = {"title": "The first question", "summary": "You can answer one question.", "decisions": [], "choices": [], "not_included": [],
         "packages": [{"name": "pytest", "for": "A tool for testing", "from": "python", "dev": True}],
         "tasks": [{"id": "t1", "agent": "tests", "goal": "red", "after": [], "summary": "Write its test", "adds": "A check that a right answer counts", "files": ["tests/test_ask.py"], **PY},
                   {"id": "t2", "agent": "backend", "goal": "green", "after": ["t1"], "summary": "Make it pass", "adds": "One question you can answer", "source": ["asked: the first question"], "files": ["src/ask.py"],
                    "protected": ["tests/test_ask.py"], **PY}]}


def test_claude_can_plan_for_a_project_with_no_files(gworld, fake, child: FakeClaude) -> None:  # noqa: F811
    with client(make_server(gworld, fake)) as c, tab(c) as (ws, _):
        action(ws, "project_new", asks(gworld))
    srv = make_server(gworld, fake)
    assert srv.app.session.active == "Atlas", "it's the project that's open the next time"
    child.plays({"steps": [call("submit_plan", slug="first", frontmatter=FIRST, body="It's the first piece.")]})
    srv.planner.new("Make the first question")
    srv.planner.thread.join(20)
    p = planning.latest("Atlas")
    assert "The project has nothing in it yet" in child.runs()[0]["stdin"]
    assert (p.status, p.made) == ("done", "first-v1"), json.dumps(child.answers(), indent=1)
