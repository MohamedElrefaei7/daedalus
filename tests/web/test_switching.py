"""Commit 26.0: he opens another project while something runs in the first. The work goes on there, and nothing crosses over."""

from __future__ import annotations

import threading
import time

import pytest
from core_conftest import head
from parallel import Truth, writes
from test_loop import plain, turn
from test_parallel import plan, two  # noqa: F401  (a fixture)
from test_several import BEARER, run_it, several
from test_strip import open_question
from vc_help import talking
from versions_help import code, finished, proj, suite, w  # noqa: F401  (fixtures)
from web_helpers import ORIGIN, client, command, make_server, tab, until

from daedalus.app import describe
from daedalus.core import items, planruns, versions
from daedalus.terminal import trying


def hello_of(name: str):
    return lambda m: m["type"] == "hello" and m["project"] == name


def switch(ws, name: str, seen: list | None = None) -> dict:
    command(ws, f"/vault {name}")
    return until(ws, hello_of(name), timeout=20, seen=seen)


def quiet(ws, seconds: float = 1.5) -> list[dict]:
    """Everything that comes in the next moment."""
    out: list[dict] = []
    until_ = time.monotonic() + seconds
    while (left := until_ - time.monotonic()) > 0:
        try:
            until(ws, lambda _m: False, timeout=left, seen=out)
        except TimeoutError:
            break
    return out


def wait_for(ok, what: str, seconds: float = 30) -> None:
    end = time.monotonic() + seconds
    while not ok():
        assert time.monotonic() < end, what
        time.sleep(0.02)


@pytest.fixture
def at_work(two):  # noqa: F811
    """A plan at work in alpha, held at its first call until ``go`` is set."""
    plan(two)
    go, begun = threading.Event(), threading.Event()
    (first, *rest), other = turn(*writes(a="A = 0")), turn(*writes(b="B = 0"))

    def held():
        begun.set()
        assert go.wait(30)
        return first
    srv, fake = several(two, {"t1": [held, *rest], "t2": other}, Truth())
    yield srv, go, begun
    go.set()


@pytest.mark.as_shipped
def test_a_plan_that_finishes_while_another_project_is_open_stays_in_its_own(two, at_work) -> None:  # noqa: F811
    """★ Break 26.0/6 target: it goes on, the menu says so, and it's added to alpha. Beta doesn't move and shows none of it."""
    srv, go, begun = at_work
    beta = two.registry.projects["beta"].parent
    before, theirs = head(two.alpha_repo), head(beta)
    with client(srv) as c, tab(c) as (ws, _):
        c.get("/api/graph", headers=BEARER)
        run_it(ws)
        assert begun.wait(20)
        seen: list[dict] = []
        got = switch(ws, "beta", seen)
        assert {p["name"]: p["note"] for p in got["projects"]}["alpha"].startswith("Working"), "the menu doesn't say that it runs"
        assert srv.busy and not srv.ui.cancelled.is_set(), "switching stopped it"
        got = c.get("/api/graph", headers=BEARER)
        assert got.json()["project"] == "beta" and got.headers["x-daedalus-project"] == "beta"
        go.set()
        (run,) = planruns.runs("alpha")
        wait_for(lambda: planruns.get(run.id).status == "done", "it didn't go on")
        wait_for(lambda: head(two.alpha_repo) != before, "it was never added to its own project")
        after = quiet(ws)
        room = srv.house.now
        assert room is not srv and room.app.session.active == "beta"
        for m in after:
            assert m.get("project", "beta") == "beta", f"alpha's {m['type']} reached beta's page"
            assert m["type"] in ("agents", "activity", "projects", "meter", "status", "hello", "notice", "runs_changed", "plans_changed", "versions_changed"), m
            assert "mathx" not in str({k: v for k, v in m.items() if k != "projects"}), f"beta's page shows alpha's plan: {m}"
        assert head(beta) == theirs and versions.actions("beta") == [] and planruns.runs("beta") == [], "it landed in beta"
        assert (two.alpha_repo / "src/a.py").read_text() == "A = 0\n"
        back = switch(ws, "alpha")
        assert back["project"] == "alpha" and srv.house.now is srv


def test_what_he_did_on_one_projects_page_never_lands_in_another(two, fake) -> None:  # noqa: F811
    srv = make_server(two, fake)
    with client(srv) as c, tab(c) as (ws, _):
        switch(ws, "beta")
        for sent in ({"type": "versions_say", "text": "put everything in"}, {"type": "action", "id": "a1", "name": "checkup", "args": {}}, {"type": "say", "text": "hello", "to": "orchestrator"}):
            ws.send_json({"v": 1, "project": "alpha", **sent})
            ws.send_json({"v": 1, "type": "command", "line": "the next"})  # always refused, so there's an answer to read
            assert until(ws, "error")["message"] == describe.sent_from("alpha"), "it was taken as beta's"
            until(ws, "error")
        got = c.post("/api/upload", headers={**BEARER, "origin": ORIGIN, "x-daedalus-project": "alpha"}, files={"file": ("a.md", b"# a")})
        assert got.status_code == 409
        assert versions.said("beta") == [] and not fake.requests


def test_each_project_keeps_its_conversation_and_its_questions(two, fake) -> None:  # noqa: F811
    srv = make_server(two, fake)
    srv.app.agent.history.append({"role": "user", "content": "about alpha"})
    answers = []
    with client(srv) as c, tab(c) as (ws, _):
        threading.Thread(target=lambda: answers.append(srv.ui.confirm("Go on with alpha? ", ("y", "n"), "")), daemon=True, name="asker").start()
        q = until(ws, "confirm_request")
        seen: list[dict] = []
        switch(ws, "beta")
        until(ws, lambda m: m["type"] == "activity" and m["snapshot"], seen=seen)
        assert not [m for m in seen if m["type"] == "confirm_request"], "alpha's question is asked in beta"
        room = srv.house.now
        assert room.app.agent.history == [] and room.app.agent is not srv.app.agent
        ws.send_json({"v": 1, "type": "confirm_response", "id": q["id"], "answer": "y"})
        assert "isn't open" in until(ws, "error")["message"] and not answers, "it was answered from beta"
        until(ws, lambda m: m["type"] == "projects")
        switch(ws, "alpha")
        assert until(ws, "confirm_request")["id"] == q["id"], "the question he left open is gone"
        ws.send_json({"v": 1, "type": "confirm_response", "id": q["id"], "answer": "n"})
        wait_for(lambda: answers == ["n"], "the answer didn't arrive")
        assert srv.app.agent.history == [{"role": "user", "content": "about alpha"}]


def test_stop_in_one_project_doesnt_stop_the_other(two, at_work) -> None:  # noqa: F811
    srv, go, begun = at_work
    with client(srv) as c, tab(c) as (ws, _):
        run_it(ws)
        assert begun.wait(20)
        switch(ws, "beta")
        ws.send_json({"v": 1, "type": "cancel"})
        ws.send_json({"v": 1, "type": "command", "line": "no slash"})
        until(ws, "error")  # Stop was before it
        assert not srv.ui.cancelled.is_set(), "it stopped the plan in alpha"
        go.set()


def test_what_waits_in_another_project_is_in_the_menu(two, fake) -> None:  # noqa: F811
    srv = make_server(two, fake)
    with client(srv) as c, tab(c) as (ws, _):
        switch(ws, "beta")
        items.hand_over(open_question(two, "Which colour is the button?"))
        m = until(ws, lambda m: m["type"] == "projects" and m["waiting"] == 1, timeout=20)
        assert {x["name"]: x["note"] for x in m["projects"]}["alpha"] == "1 waiting for you" and m["said"] == "1 waiting for you in alpha"


def test_a_project_he_hasnt_opened_yet_is_in_the_menu_too(two, fake) -> None:  # noqa: F811
    planruns_before = planruns.runs("alpha")
    srv = make_server(two, fake)
    srv.house.open("beta")
    srv.house.rooms.pop("alpha")
    items.hand_over(open_question(two, "Which colour is the button?"))
    srv.house.look()
    assert srv.house.known["alpha"] == (False, 1) and planruns.runs("alpha") == planruns_before


def test_opening_a_second_project_leaves_the_firsts_check_ins(two, fake) -> None:  # noqa: F811
    srv = make_server(two, fake)
    items.add("alpha", items.CHECKIN, "c1", None, "t2")
    srv.house.open("beta")
    assert [i.kind for i in items.waiting("alpha")] == [items.CHECKIN], "a question that's open right now was dropped"


def test_it_isnt_idle_while_the_other_project_works(two, at_work) -> None:  # noqa: F811
    srv, go, begun = at_work
    with client(srv) as c:
        with tab(c) as (ws, _):
            run_it(ws)
            assert begun.wait(20)
            switch(ws, "beta")
        srv.idle_s = srv.house.now.idle_s = 0
        wait_for(lambda: not srv.house.now.tabs, "the tab is still there")
        assert not srv.check_idle(), "it would have closed with a plan at work"
        go.set()


def test_closing_daedalus_ends_the_work_of_every_project(two, at_work) -> None:  # noqa: F811
    srv, go, begun = at_work
    with client(srv) as c, tab(c) as (ws, _):
        run_it(ws)
        assert begun.wait(20)
        switch(ws, "beta")
        threading.Timer(0.3, go.set).start()
    assert not srv.busy and srv.closing and srv.house.rooms["beta"].closing
    assert planruns.runs("alpha")[0].status == "stopped", "it went on after Daedalus closed"


def test_a_copy_with_the_same_name_in_two_projects_is_two_things(monkeypatch) -> None:
    end = threading.Event()
    t = threading.Thread(target=end.wait)
    t.start()
    monkeypatch.setattr(trying, "_live", {("alpha", "copy:mine"): (end, t)})
    assert trying.live("alpha") == ["copy:mine"] and trying.live("beta") == []
    assert not trying.stop("beta", "copy:mine") and not end.is_set(), "beta stopped alpha's"
    assert trying.stop("alpha", "copy:mine")


def test_what_he_asks_version_control_goes_to_the_project_he_sees(w, suite) -> None:  # noqa: F811
    finished(w, "fares", {"src/fares.py": "P = 1\n"})
    srv, vc, _ = talking(w, suite, understand={"wants": "add", "thing": "", "all": True})
    srv.house.open("beta")
    room = srv.house.now
    room.version_control.hear("put everything in")
    assert room.version_control.idle(60)
    assert [s.who for s in versions.said("beta")] and versions.actions("alpha") == [] and "src/fares.py" not in code(w)
    assert plain(w).active == "alpha"
