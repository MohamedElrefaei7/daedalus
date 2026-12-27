"""Adding an agent from the graph (commit 23c): exactly what he entered, only from the page, and nothing about it a surprise."""

from __future__ import annotations

import contextlib
import re

import pytest
from core_conftest import git, git_commit_all, head, write_raw
from starlette.websockets import WebSocketDisconnect
from web_helpers import HOST, ORIGIN, TOKEN, action, agents_when, client, make_server, tab, until

from daedalus.app import acts, commands, describe, newagent, workspace
from daedalus.core import notes, roles

BEARER = {"authorization": f"Bearer {TOKEN}"}
DOCS = {"name": "Docs Writer", "good_at": "Guides: “how do I…?”", "folders": ["docs", "src/api/v2"], "commands": ["pytest"], "seen": []}
NOTE = "agents/docs-writer.md"


@pytest.fixture
def proj(gworld):
    write_raw(gworld.alpha_repo, "daedalus.toml", '[sandbox]\nallow = ["pytest", "ruff", "mypy"]\nlint = "ruff check"\n\n[agents]\nmax_agents = 3\n')
    for f in ("src/api/a.py", "docs/guide.md", "docs/deep/x.md", "README.md"):
        write_raw(gworld.alpha_repo, f, "x\n")
    git_commit_all(gworld.alpha_repo)
    return gworld


def surprises(w, **kw) -> list[str]:
    args = {**DOCS, **kw}
    asked, wrong, found = newagent.check(w.session, args["name"], args["good_at"], args["folders"], args["commands"])
    assert not wrong, wrong
    return found


# What's written ---------------------------------------------------------------------------------------------------------

def test_add_it_writes_exactly_what_he_entered_and_the_agent_is_there_idle(proj, fake) -> None:
    before = head(proj.alpha_repo)
    srv = make_server(proj, fake)
    with client(srv) as c, tab(c) as (ws, _):
        c.get("/api/graph", headers=BEARER)
        done = action(ws, "agent_new", {**DOCS, "seen": surprises(proj)})
        assert done["ok"], done
        m = agents_when(ws, lambda m: len(m["agents"]) == 4)
    assert git(proj.alpha_repo, "diff", "--name-only", before, "HEAD").split() == [f"vault/{NOTE}"]
    raw, body = notes.split_frontmatter((proj.alpha / NOTE).read_text())
    fm = notes.load_frontmatter(raw)[0]
    assert (fm["name"], fm["specialty"], fm["owns"], fm["can_run"], fm["status"], fm["source"]) == (
        "Docs Writer", DOCS["good_at"], ["docs/**", "src/api/v2/**"], ["pytest"], "active", "human")
    assert "{{" not in raw + body
    new = next(a for a in m["agents"] if a["slug"] == "docs-writer")
    assert (new["name"], new["dot"], new["doing"]) == ("Docs Writer", "Idle", describe.NOTHING)
    assert roles.get(proj.session, "docs-writer").active and "docs-writer" in workspace.graph(proj.session)["agents"]
    assert "Docs Writer joined the project. It may change docs and src/api/v2, and run pytest." in re.sub("<[^>]+>", "", done["html"])


def test_an_older_vaults_template_still_makes_an_agent_that_works(proj) -> None:
    template = proj.alpha / "templates/agent.md"
    template.parent.mkdir(exist_ok=True)
    template.write_text('---\ntype: agent\nstatus: active\nname: ""\nspecialty: ""\nowns: []\ncan_run: []\ncreated: "{{date}}"\nsource: human\n'
                        'related: []\n---\n\n# {{title}}\n\n## How this agent works\n\n## Hand-offs\n')
    git_commit_all(proj.alpha_repo)
    roles.create(proj.session, "docs", "Docs", "Guides", ["docs/**"])
    assert roles.get(proj.session, "docs").how


@pytest.mark.parametrize("folders", [[], [""], ["  "], "docs", None])
def test_an_agent_with_no_folder_is_never_made(proj, fake, folders) -> None:
    """Break 23c/1 target: by the page, by the command, and by what writes the note."""
    srv = make_server(proj, fake)
    with client(srv) as c, tab(c) as (ws, _):
        done = action(ws, "agent_new", {**DOCS, "folders": folders})
        assert not done["ok"] and describe.NEW_AGENT_FOLDER.split(":")[0] in done["html"]
        ws.send_json({"v": 1, "type": "command", "line": '/agent new "Docs Writer" "Guides" --owns'})
        until(ws, lambda m: m["type"] == "status" and not m["busy"])
    with pytest.raises(roles.RoleError, match="owns is empty"):
        roles.create(proj.session, "docs-writer", "Docs Writer", "Guides", [])
    assert not (proj.alpha / NOTE).exists(), "it was made, and can't change anything"


@pytest.mark.parametrize("change", [{"name": ""}, {"name": "x" * 41}, {"name": "a\nb"}, {"name": 3}, {"name": "Backend"}, {"name": "Claude"}, {"name": "日本"},
                                    {"good_at": ""}, {"good_at": "a\nb: c"}, {"folders": ["../other"]}, {"folders": ["/etc"]}, {"folders": ["vault"]},
                                    {"folders": [".git"]}, {"commands": ["rm"]}, {"extra": 1}])
def test_what_couldnt_work_is_refused_and_nothing_is_written(proj, fake, change) -> None:
    before = head(proj.alpha_repo)
    srv = make_server(proj, fake)
    with client(srv) as c, tab(c) as (ws, _):
        assert not action(ws, "agent_new", {**DOCS, "seen": [*surprises(proj)], **change})["ok"]
    assert head(proj.alpha_repo) == before and len(list((proj.alpha / "agents").glob("*.md"))) == 3


# Only the page ------------------------------------------------------------------------------------------------------------

def test_only_the_page_can_add_one(proj, fake) -> None:
    """Break 23c/2 target: a wrong token, another site, a tab without the session, and plain HTTP."""
    srv = make_server(proj, fake)
    asks = {"v": 1, "type": "action", "id": "a1", "name": "agent_new", "args": {**DOCS, "seen": surprises(proj)}}
    with client(srv) as c:
        with c.websocket_connect(f"ws://{HOST}/ws", headers={"origin": ORIGIN}) as ws:
            ws.send_json({"v": 1, "type": "auth", "token": "x" * 43, "take_over": False})
            ws.send_json(asks)
            with pytest.raises(WebSocketDisconnect) as gone:
                until(ws, "action_done")
            assert gone.value.code == 4401, "a wrong token was let in"
        with pytest.raises(WebSocketDisconnect), c.websocket_connect(f"ws://{HOST}/ws", headers={"origin": "http://evil.example"}):
            pytest.fail("another site was let in")
        with tab(c) as (_live, _), tab(c) as (second, _):  # one that only watches
            second.send_json(asks)
            said = None
            with contextlib.suppress(TimeoutError):  # if it's done, the answer goes to the other tab, and none comes here
                said = until(second, lambda m: m["type"] in ("error", "action_done"), timeout=5)
            assert said and said["type"] == "error", "a tab that only watches wasn't refused"
        for path in ("/api/newagent", "/api/newagent_check"):
            assert c.get(path).status_code == 401
            assert c.post(path, headers=BEARER, json=asks["args"]).status_code in (403, 405)
        assert c.get("/api/newagent_check", params=DOCS, headers=BEARER).status_code == 200, "looking is all this does"
    assert not (proj.alpha / NOTE).exists()


def test_no_agent_can_add_one() -> None:
    assert "/agent" in acts.MOHAMEDS and not [a.name for a in acts.ACTS.values() if "/agent" in a.commands or a.name.startswith("agent")]
    from daedalus import mcp_server, toolset

    names = {n for mod in (mcp_server, toolset) for n in dir(mod)}
    assert not [n for n in names if re.search(r"(new|add|create)_?(agent|role)", n, re.I)]


# What would surprise him ----------------------------------------------------------------------------------------------------

def test_what_would_surprise_him_is_said_before_he_adds_it(proj) -> None:
    """Break 23c/3 target. backend has src/**."""
    clash = "Backend can already change src/api/v2. Two agents that change the same files can get in each other's way."
    assert surprises(proj) == [clash, "src/api/v2 has no files yet. It's made when the agent writes its first one."]
    assert surprises(proj, folders=["src"])[0].startswith("Backend can already change src."), "an overlap isn't shown"
    assert surprises(proj, folders=["docs"]) == []
    assert surprises(proj, folders=["docs"], commands=[]) == [describe.CANT_RUN]
    roles.create(proj.session, "docs", "Docs", "Guides", ["docs/deep/*.md"], ["pytest"])
    assert surprises(proj, folders=["docs"]) == ["Docs can already change docs. Two agents that change the same files can get in each other's way.",
                                                 describe.more_than_run(4, 3)]
    assert surprises(proj, folders=["docs/other"])[:1] == ["docs/other has no files yet. It's made when the agent writes its first one."]


def test_nothing_is_added_while_theres_something_he_hasnt_seen(proj, fake) -> None:
    """Break 23c/3 target: the server's own check, for what changed since the form looked."""
    srv = make_server(proj, fake)
    with client(srv) as c, tab(c) as (ws, _):
        done = action(ws, "agent_new", DOCS)
        assert not done["ok"] and "Backend can already change src/api/v2" in done["html"], "he isn't told about the overlap"
        assert not (proj.alpha / NOTE).exists()
        q = [("name", DOCS["name"]), ("good_at", DOCS["good_at"]), *(("folders", f) for f in DOCS["folders"]), ("commands", "pytest")]
        seen = c.get("/api/newagent_check", params=q, headers=BEARER).json()
        assert not seen["wrong"] and action(ws, "agent_new", {**DOCS, "seen": seen["surprises"]}, aid="a2")["ok"]


def test_the_form_offers_the_projects_folders_and_commands(proj) -> None:
    got = newagent.form(proj.session)
    assert {"docs", "docs/deep", "src/api"} <= {f["path"] for f in got["folders"]} and not [f for f in got["folders"] if f["path"].startswith("vault")]
    assert next(f["who"] for f in got["folders"] if f["path"] == "src/api") == "Backend can change it"
    assert [(c["name"], c["ticked"]) for c in got["commands"]] == [("pytest", True), ("ruff", True), ("mypy", False)]
    (proj.alpha_repo / "daedalus.toml").unlink()
    assert newagent.form(proj.session)["no_commands"] == describe.NO_COMMANDS_HERE


def test_the_command_does_the_same_in_the_terminal(proj, fake) -> None:
    srv = make_server(proj, fake)
    commands.dispatch(srv.app, '/agent new "Docs Writer" "Guides" --owns docs --run pytest ruff')
    assert roles.get(proj.session, "docs-writer").can_run == ("pytest", "ruff") or roles.get(proj.session, "docs-writer").missing
