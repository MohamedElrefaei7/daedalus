"""The workspace (commit 17b): the graph's positions and files, who is chipping away, the windows, and what the page
may send."""

from __future__ import annotations

import re

import pytest
from core_conftest import git_commit_all, write_note, write_raw
from fakes import reply_chunks
from test_cards import act_call, ask, of
from test_loop import Runner, proj, turn  # noqa: F401  (proj is a fixture)
from test_panels import code_world
from test_planrun import RED, make_plan, task
from test_run_integrity import CONFTEST
from web_helpers import TOKEN, client, idle_after_job, make_server, say, spy_registry, tab, until

from daedalus.app import describe, errors, layout, workspace
from daedalus.core import activity
from daedalus.web import server as srv_mod

BEARER = {"authorization": f"Bearer {TOKEN}"}


def did(agent: str, name: str, kind: str | None, target: str | None, project: str = "alpha"):
    return activity.acting(agent), activity.action(None, name, kind, target, project=project)


def act(agent: str, name: str, kind: str | None, target: str | None, say_: str = "", project: str = "alpha") -> None:
    who, doing = did(agent, name, kind, target, project)
    with who, doing as span:
        if say_:
            span.say("tool", say_)


def spots(g: dict) -> dict[str, tuple]:
    return {f["id"]: (*fo["at"], *f["off"]) for fo in g["folders"] for f in fo["files"]} | \
        {fo["id"]: tuple(fo["at"]) for fo in g["folders"]}


# The graph ------------------------------------------------------------------------------------------

def test_the_graph_has_the_notes_the_tracked_code_and_the_links(gworld) -> None:
    code_world(gworld)
    g = workspace.graph(gworld.session)
    folders = {f["id"]: f for f in g["folders"]}
    ids = {f["id"] for fo in g["folders"] for f in fo["files"]}
    assert {"alpha:decisions/storage-engine.md", "alpha:CONTEXT.md", "shared:practices/red-test-first.md",
            "src/scratch2/mathx.py", "src/top.py"} <= ids
    assert "src/scratch2/new.py" not in ids, "untracked"
    assert not [i for i in ids if i.startswith(("beta:", "gamma:", "vault/")) or "templates/" in i]
    assert folders["src/scratch2/"]["name"] == "src/scratch2" and folders["shared:practices/"]["name"] == "shared/practices"
    links = {tuple(p) for p in g["links"]}
    assert ("alpha:components/usgs-fetcher.md", "alpha:concepts/mathx-cli-spec.md") in links, "a wikilink"
    assert ("alpha:concepts/mathx-cli-spec.md", "src/scratch2/mathx.py") in links, "a code: path"
    assert set(g["agents"]) == {"orchestrator", "backend", "tests"}, "who has a note, and not Claude yet"


def test_no_secrets_file_is_drawn(gworld) -> None:
    """Break 5 target: a tracked one, and one an agent touched."""
    code_world(gworld)
    write_note(gworld.alpha, "concepts/api-secrets.md", "concept", "# Keys\n")
    act("backend", "read_code", "file", "config/.env.local")
    g = workspace.graph(gworld.session)
    drawn = repr(g)
    assert "config/settings.py" in drawn
    assert ".env" not in drawn and "api-secrets" not in drawn


def test_a_file_an_agent_just_made_is_drawn_before_its_on_main(gworld) -> None:
    act("backend", "write_code", "file", "src/brand/new.py")
    act("backend", "read_code", "file", "/etc/passwd")
    at = spots(workspace.graph(gworld.session))
    assert "src/brand/new.py" in at and not [f for f in at if "outside" in f or "passwd" in f]


def test_positions_never_jump(gworld) -> None:
    """Break 4 target: a file added to one folder moves nothing in any other."""
    code_world(gworld)
    before = spots(workspace.graph(gworld.session))
    assert before == spots(workspace.graph(gworld.session)), "the same files, the same places"
    write_raw(gworld.alpha_repo, "src/scratch2/aaa.py", "A = 1\n")
    write_note(gworld.alpha, "decisions/aaa.md", "decision", "# First\n")
    git_commit_all(gworld.alpha_repo)
    after = spots(workspace.graph(gworld.session))
    assert "src/scratch2/aaa.py" in after and "alpha:decisions/aaa.md" in after
    changed = {workspace.folder_of(f) for f, p in before.items() if after[f] != p}
    assert changed <= {"src/scratch2/", "alpha:decisions/"}, "files in other folders moved"


def test_every_place_is_on_the_stage_and_agents_never_share_one() -> None:
    for n in (1, 3, 12, 40):
        at = layout.place({f"d{i:02}/": [f"d{i:02}/f{k}.py" for k in range(5)] for i in range(n)}, ["a", "b", "c"])
        assert all(0.03 < x < .97 and .03 < y < .97 for x, y in at["folders"].values())
        assert len({tuple(p) for p in at["folders"].values()}) == n
        assert len({tuple(p) for p in at["agents"].values()}) == 3


def test_two_thousand_files_are_one_shape_with_a_count(gworld) -> None:
    for i in range(2000):
        write_raw(gworld.alpha_repo, f"data/rows/f{i:04}.py", "")
    write_note(gworld.alpha, "concepts/rows.md", "concept", "# Rows\n", code=["data/rows/f0001.py"])
    git_commit_all(gworld.alpha_repo)
    g = workspace.graph(gworld.session)
    (big,) = [f for f in g["folders"] if f["id"] == "data/rows/"]
    assert big["collapsed"] and big["name"] == "data/rows · 2,000 files" and len(big["files"]) == 2000
    assert ["alpha:concepts/rows.md", "data/rows/"] in g["links"], "a link into it ends at its shape"
    assert not any(f["collapsed"] for f in g["folders"] if f is not big)


# The cards ------------------------------------------------------------------------------------------

def test_who_is_here_and_what_each_is_doing(gworld) -> None:
    idle = workspace.agents(gworld.session, lint=errors.Sorted("alpha"))
    assert [a["slug"] for a in idle["agents"]] == ["orchestrator", "backend", "tests"]
    assert idle["count"] == "0 of 3 agents"
    assert {a["doing"] for a in idle["agents"]} == {"Nothing to do right now"}
    assert [a["lint"]["text"] for a in idle["agents"]] == ["", "Lint: clean", "Lint: clean"]
    act("claude", "read_code", "file", "src/a.py")
    who, doing = did("backend", "edit_code", "file", "src/a.py")
    with who, doing:
        now = workspace.agents(gworld.session)
    assert [(a["slug"], a["working"], a["doing"]) for a in now["agents"]] == [
        ("orchestrator", False, "Nothing to do right now"), ("backend", True, "Editing src/a.py"),
        ("tests", False, "Nothing to do right now"),
        ("claude", False, "Not reading anything right now")]
    assert now["count"] == "1 of 3 agents", "the roster; Claude isn't in it"
    assert now["agents"][3]["state"] == "Active just now" and "View only" in now["agents"][1]["about"]
    assert now["agents"][3]["about"].endswith("talk to it in the Claude app"), "the orchestrator can't message Claude"


def new_role(w, slug: str, text=lambda t: t) -> None:
    note = (w.alpha / "agents/backend.md").read_text().replace("name: Backend", f"name: {slug.title()}")
    write_raw(w.alpha, f"agents/{slug}.md", text(note))


def test_a_new_agent_shows_without_a_restart_and_a_wrong_one_says_why(gworld, fake) -> None:
    """Break 7 target, on the page: the server is running the whole time."""
    srv = make_server(gworld, fake)
    with client(srv) as c, tab(c) as (ws, _):
        first = c.get("/api/graph", headers=BEARER).json()
        assert set(first["agents"]) == {"orchestrator", "backend", "tests"}
        new_role(gworld, "docs")
        assert "docs" in [a["slug"] for a in srv.agents_now()["agents"]], "it needs a restart"
        m = until(ws, lambda m: m["type"] == "agents" and len(m["agents"]) == 4)
        docs = next(a for a in m["agents"] if a["slug"] == "docs")
        assert (docs["name"], docs["state"], m["count"]) == ("Docs", "Idle", "0 of 4 agents")
        new_role(gworld, "docs", lambda t: t.replace('owns: ["src/**"]', "owns: []"))
        m = until(ws, lambda m: m["type"] == "agents" and "fixing" in m["agents"][2]["state"])
        assert m["agents"][2]["doing"] == "owns is empty: list the files it may write, e.g. src/**"
        assert c.get("/api/transcript?agent=docs", headers=BEARER).status_code == 200


def test_add_an_agent_makes_its_note_and_opens_it(gworld, fake) -> None:
    srv = make_server(gworld, fake)
    opened: list = []
    srv.app.bridge = type("B", (), {"opener": staticmethod(opened.append)})()
    with client(srv) as c, tab(c) as (ws, _):
        for bad in ("", "  ", "x" * 41, "a\nb", 3):
            ws.send_json({"v": 1, "type": "action", "id": "a0", "name": "agent_new", "args": {"name": bad}})
            assert until(ws, "action_done")["ok"] is False
        ws.send_json({"v": 1, "type": "action", "id": "a1", "name": "agent_new", "args": {"name": "Docs Writer"}})
        done = until(ws, "action_done")
    assert done["ok"] and "agents/docs-writer.md" in done["html"]
    assert (gworld.alpha / "agents/docs-writer.md").is_file()
    assert len(opened) == 1 and "agents%2Fdocs-writer.md" in opened[0][1]


def test_deepseek_cant_add_an_agent() -> None:
    from daedalus.app import acts

    assert acts.MOHAMEDS == ("/agent", "/owns", "/correct", "/claude", "/undo", "/checked")
    assert not [a.name for a in acts.ACTS.values() if "/agent" in a.commands or a.name.startswith("agent")]


def test_agents_sit_evenly_round_the_orchestrator() -> None:
    import math

    for n in range(1, 9):
        at = layout.team([f"a{i}" for i in range(n)])
        assert at["a0"] == list(layout.MIDDLE) and len({tuple(p) for p in at.values()}) == n
        turns = sorted(math.atan2((y - layout.MIDDLE[1]) / layout.ROUND[1], (x - layout.MIDDLE[0]) / layout.ROUND[0])
                       for a, (x, y) in at.items() if a != "a0")
        gaps = [b - a for a, b in zip(turns, turns[1:])]
        assert all(abs(g - 2 * math.pi / (n - 1)) < .01 for g in gaps), "evenly"
        assert not [p for a, p in at.items() if a != "a0" and p[1] > layout.MIDDLE[1] and abs(p[0] - .5) < .05], \
            "none in the way of the line to Mohamed"


def test_claude_leaves_after_ten_minutes(gworld) -> None:
    import sqlite3

    act("claude", "read_code", "file", "src/a.py")
    act("claude", "submit_plan", "plan", "x")
    con = sqlite3.connect(activity.activity_path())
    con.execute("UPDATE events SET at = '2026-01-01T00:00:00.000Z' WHERE kind = 'read'")
    con.commit()
    con.close()
    assert [a["slug"] for a in workspace.agents(gworld.session)["agents"]] == ["orchestrator", "backend", "tests"]


def test_an_agent_waiting_on_mohamed_isnt_chipping_away(gworld) -> None:
    """Break 7 target, even with something of its own still open."""
    who, doing = did("backend", "run", "command", "pytest -q")
    with who, doing:
        waits = workspace.agents(gworld.session, questions=("backend",))
        assert waits["count"] == "0 of 3 agents"
        backend = waits["agents"][1]
        assert (backend["working"], backend["state"], backend["tone"]) == (False, "Waiting for you", "warn")
        assert waits["agents"][0]["state"] == waits["waiting_text"] == "1 waiting for you"
        assert [a["asking"] for a in waits["agents"]] == [False, True, False], "its arrow points at Mohamed"
        assert workspace.agents(gworld.session)["count"] == "1 of 3 agents"


def test_a_real_run_and_its_check_in_reach_the_workspace(proj, fake) -> None:
    make_plan(proj, task("t1", max_iterations=2))
    fake.responses += [*turn(CONFTEST, done="tweaked conftest")]
    srv = make_server(proj, fake)
    srv.app.runner = Runner(RED, RED, RED)
    with client(srv) as c, tab(c) as (ws, _):
        c.get("/api/graph", headers=BEARER)
        ws.send_json({"v": 1, "type": "action", "id": "r1", "name": "run", "args": {"plan": "mathx"}})
        asked = until(ws, "confirm_request", timeout=30)
        assert asked["heading"] == "Backend has stopped to check in with you. How should it go on?"
        assert asked["facts"][0] == "Why now: config changed: tests/conftest.py"
        assert asked["facts"][1].startswith("Try 1 of 2") and any("+# a config edit" in f for f in asked["facts"])
        waits = until(ws, lambda m: m["type"] == "agents" and m["waiting"] == 1
                      and m["count"] == "0 of 3 agents")  # once the orchestrator has heard of it
        assert waits["agents"][1]["state"] == "Waiting for you"
        got = c.get("/api/transcript?agent=backend", headers=BEARER).json()
        ws.send_json({"v": 1, "type": "confirm_response", "id": asked["id"], "answer": "s"})
        until(ws, "action_done", timeout=30)
        after = until(ws, lambda m: m["type"] == "agents" and m["waiting"] == 0)
    assert after["agents"][1]["state"] == "t1: stopped at a check-in"
    wrote = [e for e in got["entries"] if e["kind"] == "write" and e["label"].endswith("conftest.py")]
    assert len(wrote) == 1 and "add" in {ln["cls"] for ln in wrote[0]["lines"]}


def test_the_try_count_comes_from_the_plan(proj) -> None:
    from daedalus.core import planruns

    p = make_plan(proj, task("t1", max_iterations=4))
    run = planruns.create(plan_change_id=p.id, project="alpha", slug="mathx", version=1, branch="b",
                          worktree_path="/w", wt_slug="plan-mathx-v1", task_rows=[("t1", "task t1")])
    with planruns.claim("alpha", run.id):
        planruns.set_run(run.id, "running")
        planruns.set_task(run.id, "t1", status="running", iterations=1)
        assert workspace.agents(proj.session)["agents"][1]["state"] == "Working on t1, try 2 of 4"


def test_the_cards_come_over_the_socket_with_lint_and_the_meter_in_pieces(gworld, fake) -> None:
    write_note(gworld.alpha, "concepts/bad.md", "concept", "# Bad\n\n[[nowhere-at-all]]\n", code=["src/a.py"])
    srv = make_server(gworld, fake)
    with client(srv) as c, tab(c) as (ws, hello):
        c.get("/api/graph", headers=BEARER)
        m = until(ws, lambda m: m["type"] == "agents" and "error" in m["agents"][0]["lint"]["text"])
    lint = m["agents"][0]["lint"]
    assert lint["text"] == "1 lint error no agent owns, and the code wasn't checked" and "concepts/bad.md" in lint["lines"][1]
    assert (m["count"], m["count_said"], m["behind"]) == ("0 of 3 agents", "0 of 3 agents working", "")
    bar = hello["meter"]["bar"]
    assert bar["today"] == "$0.0000 of $1" and bar["share"] == 0 and bar["up"] == "↑ 0"
    assert [p["note"] for p in hello["projects"] if p["active"]] == ["Open now"]


# The windows ----------------------------------------------------------------------------------------

def test_a_window_has_every_action_in_its_real_order(gworld, fake) -> None:
    """With the JS test "past five waiting…", break 3's target: what the graph skips is still here."""
    for n in range(20):
        act("backend", "read_code", "file", f"src/f{n:02}.py", f"✓ Read f{n:02}.py")
    act("claude", "read_code", "file", "src/claudes.py")
    srv = make_server(gworld, fake)
    with client(srv) as c:
        def get(**q):
            return c.get("/api/transcript", params={"agent": "backend", **q}, headers=BEARER).json()

        got = get()
        assert [e["label"] for e in got["entries"]] == [f"Reading src/f{n:02}.py" for n in range(20)]
        step = got["entries"][3]
        assert (step["show"], step["verb"], step["rest"], step["lines"]) == ("step", "Read", "src/f03.py", []), "nothing said twice"
        assert get(event=got["event"], row=got["row"])["entries"] == []
        act("backend", "write_code", "file", "src/new.py", "✓ Wrote new.py\n+X = 1")
        (new,) = get(event=got["event"], row=got["row"])["entries"]
        assert [ln["cls"] for ln in new["lines"]] == ["add"] and new["outcome"] == "ok"
        assert c.get("/api/transcript?agent=nobody", headers=BEARER).status_code == 404
        assert c.get("/api/transcript?agent=backend").status_code == 401
        assert c.get("/api/graph").status_code == 401


def test_a_long_window_says_what_it_leaves_out(gworld) -> None:
    for n in range(4):
        act("backend", "read_code", "file", f"src/f{n}.py")
    got = activity.transcript("alpha", "backend", limit=3)
    assert len(got["actions"]) == 3 and got["earlier"] == 1
    assert describe.earlier(1) == "1 earlier action not shown here"
    assert workspace.transcript(gworld.session, "backend")["earlier"] == ""


def test_a_transcript_is_cleaned_text(gworld, fake) -> None:
    act("backend", "run", "command", "pytest -q", "✓ Ran `pytest -q`: it passed\n\x1b[31mFAILED\x1b[0m <img src=x onerror=alert(1)>\x07")
    srv = make_server(gworld, fake)
    with client(srv) as c:
        (e,) = c.get("/api/transcript?agent=backend", headers=BEARER).json()["entries"]
    assert e["lines"][1] == {"cls": "code", "text": "FAILED <img src=x onerror=alert(1)>"}


@pytest.mark.parametrize("to", ["tests", "claude", "picker", "backend", "", "Orchestrator"])
def test_only_the_orchestrator_takes_a_message(gworld, fake, to) -> None:
    """Break 6 target."""
    srv = make_server(gworld, fake)
    with client(srv) as c, tab(c) as (ws, _):
        ws.send_json({"v": 1, "type": "say", "text": "do this", "to": to})
        assert "is view only" in until(ws, "error")["message"]
    assert fake.requests == [] and srv.worker is None


def test_a_message_to_the_orchestrator_is_the_chat(gworld, fake) -> None:
    fake.responses.append(reply_chunks("Hello."))
    srv = make_server(gworld, fake)
    with client(srv) as c, tab(c) as (ws, _):
        ws.send_json({"v": 1, "type": "say", "text": "hi", "to": "orchestrator"})
        idle_after_job(ws)
        got = c.get("/api/transcript?agent=orchestrator", headers=BEARER).json()["entries"]
    assert [(ln["cls"], ln["text"]) for e in got for ln in e["lines"]] == [("you", "hi"), ("said", "Hello.")]
    assert got[0]["label"] == ""


# Tokens by agent (commit 22.0) ----------------------------------------------------------------------------

def test_the_rings_rows_are_the_whole_ledger_in_the_agents_own_colours(gworld) -> None:
    """Break 3 target: every row of the day, by the agent that made the call, whoever it is."""
    from decimal import Decimal

    from daedalus.terminal import ledger, meter
    from daedalus.terminal.config import Config
    from daedalus.terminal.pricing import Usage

    for agent, n in (("backend", 100), ("tests", 50), ("orchestrator", 400), ("picker", 7), ("somebody-elses", 3)):
        with activity.acting(agent):
            row = ledger.reserve(session_id="s", model="deepseek-flash", when=ledger.utc_now(), peak=False, input_tokens=1,
                                 max_tokens=1, worst_case=Decimal("0.01"), daily_cap=9.0)
        ledger.settle(row, Usage(n, n, n, 0), Decimal("0.001"), estimated=False)
    with ledger.closing(ledger.connect()) as con:
        con.execute("UPDATE calls SET agent = NULL WHERE agent = 'somebody-elses'")  # from before the ledger said who
        con.commit()
    m = meter.snapshot(Config())
    rows = workspace.tokens(gworld.session, m.agents)
    assert [(r["name"], r["colour"]) for r in rows] == [
        ("Orchestrator", 1), ("Backend", 2), ("Tests", 3), ("Context picker", 4), ("Not recorded", 0)]
    t = ledger.totals()
    assert (sum(r["input"] for r in rows), sum(r["output"] for r in rows)) == (
        t.prompt_cache_hit + t.prompt_cache_miss, t.completion) == (m.input_tokens, m.output_tokens) == (1120, 560)


# The page -------------------------------------------------------------------------------------------

WORKSPACE_FILES = ("index.html", "workspace.css", "workspace.js", "graph.js", "windows.js", "feed.js", "slots.js",
                   "turn.js", "targets.js", "drawer.js", "decisions.js", "items.js", "questions.js", "dom.js", "split.js",
                   "phrases.js", "rings.js", "wires.js", "names.js", "checkup.js")


def test_every_colour_is_in_the_variables_file() -> None:
    """Break 9 target."""
    names = "red|green|blue|white|black|gr[ae]y|orange|purple|yellow|teal|pink|silver|gold|navy|cyan|magenta"
    literal = re.compile(r"#[0-9a-fA-F]{3,8}\b(?![-\w])|\b(?:rgba?|hsla?|oklch|oklab|lab|lch|hwb|color|light-dark)\("
                         rf"|:\s*(?:{names})\s*[;}}]|[\"'](?:{names})[\"']")
    for name in WORKSPACE_FILES:
        text = (srv_mod.STATIC / name).read_text()
        assert not literal.findall(text), f"{name} names a colour"
    colors = (srv_mod.STATIC / "colors.css").read_text()
    defined = set(re.findall(r"^\s*(--[a-z]+\d*):", colors, re.M))
    assert {"--ring", "--arrow", "--read", "--write", "--ask", "--stage"} <= defined
    used = set(re.findall(r"var\((--[a-z]+\d*)\)", (srv_mod.STATIC / "workspace.css").read_text())) - {"--c", "--tone"}
    assert used <= defined, f"undefined: {used - defined}"


def _colour(name: str, dark: bool) -> tuple[float, float, float]:
    """A variable's colour, in linear light."""
    text = re.search(rf"--{name}:\s*(.*?);", (srv_mod.STATIC / "colors.css").read_text()).group(1)
    code = re.findall(r"#([0-9a-f]{6})", text)[-1 if dark else 0]
    parts = [int(code[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    return tuple(x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in parts)


# How each kind of colour blindness sees linear light (Machado, Oliveira and Fernandes, 2009, at full strength).
SIGHT = {
    "full colour": ((1, 0, 0), (0, 1, 0), (0, 0, 1)),
    "protanopia": ((0.152286, 1.052583, -0.204868), (0.114503, 0.786281, 0.099216), (-0.003882, -0.048116, 1.051998)),
    "deuteranopia": ((0.367322, 0.860646, -0.227968), (0.280085, 0.672501, 0.047413), (-0.011820, 0.042940, 0.968881)),
    "tritanopia": ((1.255528, -0.076749, -0.178779), (-0.078411, 0.930809, 0.147602), (0.004733, 0.691367, 0.303900)),
}


def _lab(rgb: tuple[float, float, float]) -> tuple[float, float, float]:
    r, g, b = (min(1.0, max(0.0, x)) for x in rgb)
    xyz = ((0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047, 0.2126 * r + 0.7152 * g + 0.0722 * b,
           (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883)
    x, y, z = (v ** (1 / 3) if v > 0.008856 else 7.787 * v + 16 / 116 for v in xyz)
    return 116 * y - 16, 500 * (x - y), 200 * (y - z)


def test_the_first_three_agents_are_told_apart_by_everyone() -> None:
    """Commit 22.0: marble, green and sandstone as a set, for each kind of colour blindness, on a light and a dark page.
    2 is about the least a person sees. The closest pair is green and sandstone with protanopia, at 14."""
    for dark in (False, True):
        three = [_colour(f"a{i}", dark) for i in (1, 2, 3)]
        for sight, m in SIGHT.items():
            seen = [_lab(tuple(sum(k * v for k, v in zip(row, c, strict=True)) for row in m)) for c in three]
            for i, j in ((0, 1), (0, 2), (1, 2)):
                apart = sum((a - b) ** 2 for a, b in zip(seen[i], seen[j], strict=True)) ** 0.5
                assert apart > 12, f"agents {i + 1} and {j + 1} look alike with {sight}, dark={dark}: {apart:.0f}"


def test_the_colours_mohamed_chose() -> None:
    """Commit 22.0: what an arrow says, on a dark page and on a light one."""
    colors = (srv_mod.STATIC / "colors.css").read_text()
    for name, value in {"ring": "#2f9e77", "write": "#ff914d", "read": "light-dark(#0b8f96, #5ce1e6)",
                        "ask": "light-dark(#17181a, #ffffff)", "arrow": "light-dark(#17181a, #ffffff)"}.items():
        assert f"--{name}: {value};" in colors, name
    css, page = (srv_mod.STATIC / "workspace.css").read_text(), (srv_mod.STATIC / "index.html").read_text()
    assert "dashed" not in re.search(r'<div class="key">.*', page).group(0) and ".key .dashed" not in css
    assert ".beam.act-ask" not in css, "an asking line is dashed and moves like the others"


def test_the_page_never_parses_html() -> None:
    """Break 8's other half: only the drawer inserts HTML, and only the server's rendering of a note."""
    for name in WORKSPACE_FILES:
        text = (srv_mod.STATIC / name).read_text()
        found = [ln.strip() for ln in text.splitlines()
                 if re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|createContextualFragment", ln)]
        assert found == (["els.body.innerHTML = n.html; // server-rendered, like model output: no raw HTML, safe "
                          "links only"] if name == "drawer.js" else []), name


def test_the_workspace_is_the_front_page(gworld, fake) -> None:
    srv = make_server(gworld, fake)
    with client(srv) as c:
        assert "/static/workspace.js" in c.get("/").text and 'href="/plans"' in c.get("/").text
        font = c.get("/static/michroma.woff2")
        assert font.headers["content-type"] == "font/woff2" and font.content[:4] == b"wOF2"
        assert "SIL OPEN FONT LICENSE" in c.get("/static/michroma-ofl.txt").text


def test_what_the_page_does_goes_through_the_command_layer(gworld, fake) -> None:
    """Break 10 target: a card's Do it and the project menu each reach the one registry, and nothing else changes
    anything."""
    reg, calls = spy_registry()
    srv = make_server(gworld, fake, registry=reg)
    with client(srv) as c, tab(c) as (ws, _):
        (card,) = of(ask(fake, ws, "a worktree", act_call("wt_new", {"slug": "tidy"})), "card")
        assert calls == []
        ws.send_json({"v": 1, "type": "card_response", "id": card["id"], "choice": "do"})
        assert until(ws, "card_done")["status"] == "done"
        assert calls == [("/wt", "new tidy")]
        ws.send_json({"v": 1, "type": "command", "line": "/vault beta"})
        until(ws, lambda m: m["type"] == "hello" and m["project"] == "beta")
    assert calls == [("/wt", "new tidy"), ("/vault", "beta")]
    sent = set(re.findall(r'send\(\{ type: "(\w+)"', "".join(
        (srv_mod.STATIC / name).read_text() for name in ("workspace.js", "questions.js"))))
    assert (srv_mod.STATIC / "workspace.js").read_text().count("send({ ...sayMessage(text, composer.ref, composer.quote), to: log.agent() })") == 1
    assert sent == {"command", "cancel", "confirm_response", "show_drafts", "action",
                    "picker_ask"}, "a new way to act needs a test here"  # 16b's bar: test_seen, test_picker


def test_a_long_list_of_facts_says_how_much_isnt_shown() -> None:
    """Break 5's other half: the count is the server's, and what an agent asked is never cut."""
    facts = [f"fact {n}" for n in range(5)] + ["Each file:\n a\n b\n c"]
    assert describe.short_facts(facts) == ([*facts[:5], "Each file:"], "Show all (3 more lines)")
    assert describe.short_facts(facts[:5]) == (facts[:5], "")
    asked = "Backend asks:\n" + "\n".join("abcdefgh")
    assert describe.short_facts([asked, "About src/a.py"], whole=1) == ([asked], "Show all (1 more line)")


def test_a_reply_reads_as_text() -> None:
    assert describe.plain_reply("## Now\n\n**Tests** is on `t1`, 2**3 = 8, **two\nlines**") == \
        "Now\n\nTests is on `t1`, 2**3 = 8, **two\nlines**"
    assert describe.plain_reply('{"lessons": [{"title": "Check it all", "fix": "Read the whole output"}]}') == \
        "What it learned:\nCheck it all. Read the whole output"
    assert describe.plain_reply('{"lessons": [{"title": "cut') == "Wrote up what it learned."


def test_the_loops_own_checks_show_their_result(gworld) -> None:
    from types import SimpleNamespace

    from daedalus.terminal.loop import _with_its_result

    @activity.recorded("run", lambda s, argv, wt: ("command", " ".join(argv)))
    def check(session, argv, wt):
        return SimpleNamespace(exit_code=1, timed_out=False, stdout_tail="1 failed in 0.04s\n")

    with activity.acting("backend", gworld.session):
        assert _with_its_result(check)(gworld.session, ["pytest", "-q"], gworld.alpha_repo).exit_code == 1
    (e,) = workspace.transcript(gworld.session, "backend")["entries"]
    assert [ln["text"] for ln in e["lines"]] == ["Exit 1", "1 failed in 0.04s"]
    assert (e["verb"], e["rest"], e["doing"]) == ("Ran", "pytest -q", "running pytest -q")


def test_a_question_reads_without_the_terminals_keys() -> None:
    assert describe.question("merge", "Merge an unfinished plan run? [y/N] ") == "Merge an unfinished plan run?"
    assert describe.question("", "Drop it / [s]top? ") == "Drop it / stop?"
    assert describe.question("satisfied", "It holds. [a]ccept / [s]top? ", "Backend") == \
        "Backend says there's nothing to change. Is that right?"


def test_every_card_reads_as_plain_words() -> None:
    from daedalus.app import acts

    cards = {a.name for a in acts.ACTS.values() if a.tier == "card"}
    assert cards == set(describe.CARD_VERBS), "a new card needs its words in describe.CARD_VERBS"


__all__ = ["say"]
