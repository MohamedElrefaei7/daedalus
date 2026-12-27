"""One page (commit 21c): everything the page before the workspace, ``/classic``, could do, and where each is now."""

from __future__ import annotations

import re

import pytest
from web_helpers import client, make_server

from daedalus.app import acts
from daedalus.web import server as srv_mod
from daedalus.web.server import create_app

# (what it could do, where it is now, how that's proved): "<file>: <words in it>", "act: <acts>" (ask the orchestrator),
# "server: <route or message>", or "" for no home.
CLASSIC = [
    ("switch projects", "the project menu", "workspace.js: /vault ${p.name}"),
    ("the session's tokens and cost against the caps", "the top bar", "workspace.js: onMeter"),
    ("talk to the orchestrator, and see its reply as it's written", "its window, Activity", "workspace.js: sayMessage(text"),
    ("type a command that starts with /", "its message box", 'workspace.js: type: "command", line: typed'),
    ("stop", "its window", 'workspace.js: type: "cancel"'),
    ("each step it takes, and what came of it", "its window, Activity", "windows.js: stepNode"),
    ("answer a card, with its tick or the name to type", "Decisions", "workspace.js: buildCard"),
    ("see the drafts that wait behind the first three", "Decisions", 'workspace.js: "show_drafts"'),
    ("answer a question a command asks, a written answer too", "Decisions", "questions.js: input"),
    ("what a command printed", "Activity", "workspace.js: notice:"),
    ("a check-in, and the dot in the title", "Decisions, and the title", "workspace.js: titleWithBadge"),
    ("take over from another tab", "the banner", "workspace.js: session.takeOver"),
    ("your own colours in ui.css", "the workspace links it too", "index.html: /user.css"),
    ("open a note from a list", "press it on the graph", "workspace.js: showNote(id)"),
    ("a note, read-only, with its links and Open in Obsidian", "the same drawer", "workspace.js: initDrawer"),
    ("choose files and folders for Claude", "Claude sees, on the graph", "choose.js: context_add"),
    ("take one file out of a chosen folder", "press it on the graph", "choose.js: context_rm"),
    ("the picker, its Undo and Add anyway", "the bar on the graph", "choose.js: context_undo"),
    ("why a chosen file is there", "hover it", "graph.js: why"),
    ("how big the set is, against its limit", "the line under the bar", "choose.js: now"),
    ("use and save a set", "Saved sets, under the bar", "choose.js: context_use"),
    ("add a note with its code", "ask the orchestrator", "act: context_add"),
    ("a file git doesn't track, or one found by name", "the bar on the graph, or ask the orchestrator", "act: context_add"),
    ("the size of each entry", "ask the orchestrator", "act: context_show"),
    ("add what Claude read to the set", "press it on the graph", "choose.js: context_add"),
    ("what Claude read last, refused first, with reasons", "its window, and hovering it", "workspace.js: showFrom"),
    ("lint errors, and what to do about each", "the agents' cards, and Decisions", "agentcard.js: lint.lines"),
    ("lint warnings and notes, and every project's", "ask the orchestrator", "act: lint"),
    ("add a file by dropping it", "anywhere on the page, or Add a file", "uploads.js: /api/upload"),
    ("ask about text you select", "anywhere on the page", "ask.js: createAsk"),
]

# Mohamed let these go when /classic was removed: the terminal still shows the first, third and fourth, and the records
# behind the third and fifth are kept.
LET_GO = ("the model's reasoning", "a step's exact arguments and whole result", "what each reply cost",
          "which branch coder mode is on", "what Claude read in earlier sittings that led to no plan",
          "the picker's earlier requests")


@pytest.mark.parametrize(("what", "where", "proof"), CLASSIC, ids=[c[0] for c in CLASSIC])
def test_everything_classic_could_do_has_a_home(what, where, proof) -> None:
    assert where and proof, f"/classic could show {what!r}, and nothing else can"
    kind, _, words = proof.partition(": ")
    if kind == "act":
        assert set(words.split()) <= set(acts.ACTS), words
    else:
        assert words in (srv_mod.STATIC / kind).read_text(), f"{what!r}: {where} doesn't do it"


def test_nothing_is_left_of_classic(gworld, fake) -> None:
    """★ Its address opens the workspace, no page or script names it, and every file there is one the workspace uses."""
    with client(make_server(gworld, fake)) as c:
        r = c.get("/classic", follow_redirects=False)
        assert r.status_code == 307 and r.headers["location"] == "/"
        assert "/static/workspace.js" in c.get("/classic").text
    files = {f.name: f.read_text() for f in srv_mod.STATIC.iterdir() if f.suffix in (".html", ".js", ".css")}
    linking = [n for n, text in files.items() if "classic" in text.lower()]
    assert not linking, f"these still name /classic: {linking}"
    used, todo = set(), ["index.html"]
    while todo:
        name = todo.pop()
        if name in used:
            continue
        used.add(name)
        assert (srv_mod.STATIC / name).is_file(), f"the workspace loads {name}, which isn't there"
        if name in files:
            todo += re.findall(r'(?:/static/|from "\./|import\("\./|url\(["\']?(?:/static/|\./)?)([\w.-]+\.\w+)', files[name])
    left = {f.name for f in srv_mod.STATIC.iterdir()} - used - {"michroma-ofl.txt"}
    assert not left, f"files nothing on the workspace loads: {sorted(left)}"


def test_every_address_the_page_asks_for_is_served_and_every_one_served_is_asked_for(gworld, fake) -> None:
    js = "".join(f.read_text() for f in srv_mod.STATIC.glob("*.js"))
    asked = set(re.findall(r"/api/\w+", js))
    served = {r.path for r in create_app(make_server(gworld, fake)).app.routes if r.path.startswith("/api/")}
    assert asked <= served, f"the page asks for {sorted(asked - served)}, and nothing answers"
    assert served - asked <= {"/api/hello", "/api/shutdown"}, f"only /classic asked for {sorted(served - asked)}"
