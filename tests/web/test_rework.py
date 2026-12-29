"""Commit 25c, E3: a part of a plan that got stuck is worked on another way. ★ Without him only when everything he'd notice stays the same."""

from __future__ import annotations

import json
import re
import threading
import time

import pytest
from core_conftest import git, write_raw
from fakes import reply_chunks
from parallel import small_repo, writes
from test_loop import plain, proj, project, turn  # noqa: F401  (proj is a fixture)
from test_orchestrator import tool
from test_parallel import A
from test_planrun import make_plan, statuses, task, with_spec
from test_several import BEARER, run_it, several
from web_helpers import action, client, on_versions, tab, until

from daedalus.app import acts, describe, planpage, waiting
from daedalus.app.orchestrator import SPECS
from daedalus.core import planruns, plans, queue, rework, versions

GAVE_UP = turn(done="gave up")
B, C = "tests/test_b.py::test_b", "tests/test_c.py::test_c"
STUCK = {"summary": "the window with its buttons", "adds": "A window with buttons", "files": ["src/b.py", "src/c.py"], "red_test": [B, C],
         "done_when": "pytest -q tests/test_b.py tests/test_c.py", "after": ["t1"], "max_iterations": 1, "budget_usd": 0.2}
PIECES = [{"does": "The window", "files": ["src/b.py"], "red_test": [B], "done_when": "pytest -q tests/test_b.py", "tries": 2},
          {"does": "Its buttons", "files": ["src/c.py"], "red_test": [C], "done_when": "pytest -q tests/test_c.py", "tries": 2}]


@pytest.fixture
def calc(tmp_path, monkeypatch, _golden_git_world):
    def more(w):
        small_repo(w)
        write_raw(w.alpha_repo, "src/c.py", "C = 1\n")
        write_raw(w.alpha_repo, "tests/test_c.py", 'def test_c():\n    assert src("c").C == 0\n')
        with_spec(w)
    return project(tmp_path, monkeypatch, "calc", more)


def the_plan(w, **kw) -> queue.Proposal:
    return make_plan(w, task("t1", **A), task("t2", **{**STUCK, **kw}), task("t3", files=["src/d.py", "tests/test_d.py"], red_test=["tests/test_d.py"], after=["t2"], done_when="pytest -q tests/test_d.py"),
                     slug="calculator")


def failed(w, version: int = 1, slug: str = "calculator") -> planruns.PlanRun:
    """The records of a run whose t2 used up its tries."""
    p = next(v for v in plans.versions(plain(w), slug) if v.version == version)
    branch = f"agent/plan-{slug}-v{version}"
    path = w.root / f"wt-{version}"
    git(w.alpha_repo, "worktree", "add", "-q", "-b", branch, str(path))
    run = planruns.create(plan_change_id=p.id, project="alpha", slug=slug, version=version, branch=branch, worktree_path=str(path), wt_slug=f"plan-{slug}-v{version}",
                          task_rows=[(t.id, t.summary) for t in plans.view((w.alpha / f"plans/{slug}-v{version}.md").read_text(), f"plans/{slug}-v{version}.md").tasks])
    planruns.set_task(run.id, "t1", status="done", iterations=1)
    planruns.set_task(run.id, "t2", status="failed", iterations=1, stop_reason="max_iterations")
    planruns.set_run(run.id, "failed", reason="needs_revision", text="t2: out of tries")
    return planruns.get(run.id)


def changed(at: int, **kw) -> list[dict]:
    return [{**p, **kw} if n == at else dict(p) for n, p in enumerate(PIECES)]


# What stays the same ----------------------------------------------------------------------------------------------------

def test_smaller_pieces_with_the_same_of_everything_need_nothing_from_him(calc) -> None:
    the_plan(calc)
    run, s = failed(calc), plain(calc)
    new, _body, differ = rework.look(s, run, "t2", PIECES)
    assert differ == [], differ
    ids = [(t["id"], t["after"]) for t in new["tasks"]]
    assert ids == [("t1", []), ("t4", ["t1"]), ("t2", ["t4"]), ("t3", ["t2"])], "what waited for the stuck part no longer does"
    assert sum(t["budget_usd"] for t in new["tasks"] if t["id"] in ("t4", "t2")) <= 0.2
    assert rework.look(s, run, "t2", [{"tries": 4}])[2] == [], "the same work with more tries is the same work"


@pytest.mark.parametrize("what, pieces", [
    ("checks", changed(1, red_test=[B])),  # nothing has to make test_c fail and then pass
    ("checks", changed(1, done_when="pytest -q tests/test_b.py")),
    ("files", changed(0, files=["src/b.py", "src/new.py"])),
    ("files", changed(1, files=["src/b.py"])),
    ("budget", changed(0, budget_usd=0.9)),
    ("adds", changed(0, adds="A window")),
    ("adds", [{"tries": 4, "adds": "A window with buttons and a display"}]),
    ("checks", changed(0, does="The window, with noqa where the style check complains"))])
def test_a_change_he_would_notice_never_goes_through_without_him(calc, what, pieces) -> None:
    """Break 3 target: each thing by itself."""
    the_plan(calc)
    run, s = failed(calc), plain(calc)
    assert what in [k for k, _ in rework.look(s, run, "t2", pieces)[2]], "it isn't seen"
    assert not rework.only_way(s, run, {"task": "t2", "pieces": pieces})
    srv, _ = several(calc, {})
    before = git(calc.alpha_repo, "rev-parse", "HEAD")
    out = tool(srv, "rework", task="t2", pieces=pieces)
    assert not out.ok, f"{what} changed, and he wasn't asked"
    assert "Mohamed's to decide" in out.text or "adds" in out.text
    assert git(calc.alpha_repo, "rev-parse", "HEAD") == before and len(plans.versions(s, "calculator")) == 1 and rework.all_of("alpha") == []
    assert queue.select(vault="alpha", status="pending") == [], "something of it was left behind"


def test_what_it_cost_already_counts(calc) -> None:
    the_plan(calc)
    run = failed(calc)
    planruns.set_task(run.id, "t2", cost_usd=0.15)
    new, _, differ = rework.look(plain(calc), run, "t2", PIECES)
    assert not differ and sum(t["budget_usd"] for t in new["tasks"] if t["id"] in ("t4", "t2")) <= 0.05 + 1e-9, "he'd pay more than he approved"
    planruns.set_task(run.id, "t2", cost_usd=0.2)
    assert [k for k, _ in rework.look(plain(calc), run, "t2", PIECES)[2]] == ["budget"]


@pytest.mark.parametrize("change", ["title", "leaves_alone", "another task", "decisions", "protected", "agent", "may pass"])
def test_every_other_part_of_the_plan_is_compared_too(change) -> None:
    old = {"title": "T", "summary": "S", "tasks": [{"id": "t1", "after": []}, {**STUCK, "id": "t2", "goal": "green", "agent": "backend", "protected": ["tests/test_b.py"]}],
           "decisions": [{"category": "schema", "choice": "x", "basis": "[[a]]"}], "leaves_alone": "All of it"}
    new = json.loads(json.dumps(old))
    assert rework.differences(old, new, "t2") == []
    if change in ("title", "leaves_alone"):
        new[change] = "Something else"
    elif change == "another task":
        new["tasks"][0]["done_when"] = "true"
    elif change == "decisions":
        new["decisions"][0]["choice"] = "y"
    else:
        new["tasks"][1].update({"protected": {"protected": []}, "agent": {"agent": "tests"}, "may pass": {"red_test": [B, C, {"test": "tests/test_a.py::test_a", "passes_because": "x"}]}}[change])
    assert rework.differences(old, new, "t2"), f"{change} changed, and it's called the same"


# Going on ------------------------------------------------------------------------------------------------------------------

def rework_when_stuck(pieces):
    def event(said: str):
        if "## t2 is stuck" in said and '"plan": "calculator-v2"' not in said:
            return reply_chunks(tool_calls=[{"name": "rework", "args": {"task": "t2", "pieces": pieces}, "id": "w1"}])
        return None
    return event


def test_a_stuck_part_goes_on_in_smaller_pieces_and_he_is_told(calc) -> None:
    """The whole of it: nothing is asked, what was done isn't done again, and one line says what happened."""
    the_plan(calc)
    srv, fake = several(calc, {"t1": turn(*writes(a="A = 0")), "t4": turn(*writes(b="B = 0")), "t2": [*GAVE_UP, *turn(*writes(c="C = 0"))],
                               "t3": turn(*writes(d="D = 0", test_d='def test_d():\n    assert src("d").D == 0'))})
    fake.event = rework_when_stuck(PIECES)
    seen: list = []
    with client(srv) as c, tab(c) as (ws, _):
        c.get("/api/graph", headers=BEARER)
        ws.send_json({"v": 1, "type": "action", "id": "r1", "name": "run", "args": {"plan": "calculator"}})
        until(ws, lambda m: m["type"] == "agents" and "calculator plan got stuck. I split the work into smaller pieces, and it's moving again." in json.dumps(m), timeout=60, seen=seen)
        deadline = time.monotonic() + 60
        while (planruns.latest("alpha").version, planruns.latest("alpha").status) != (2, "done") and time.monotonic() < deadline:
            time.sleep(0.05)
    run = planruns.latest("alpha")
    assert (run.version, run.status) == (2, "done"), (run.stop_text, statuses(run.id))
    assert [t.task_id for t in planruns.tasks(run.id)] == ["t1", "t4", "t2", "t3"]
    assert not [i for m in seen if m["type"] == "agents" for i in m["items"]], "he was asked about it"
    old = planruns.runs("alpha")[-1]
    assert planruns.tasks(old.id)[0].run_id == planruns.tasks(run.id)[0].run_id, "what was finished was done again"
    (made,) = rework.all_of("alpha")
    assert (made.who, made.was, made.now, made.pieces) == ("standing", 1, 2, 2)
    log = git(calc.alpha_repo, "log", "--format=%s%n%b", "-5")
    assert "plan calculator-v2 goes on another way, by his standing setting" in log and "Mohamed" not in log
    (row,) = waiting.another_way(plain(calc))["rows"]
    assert row["title"] == "calculator plan got stuck. I split the work into smaller pieces, and it went on.", "it isn't moving any more"
    note = (calc.alpha / "plans/calculator-v2.md").read_text()
    assert "by his standing setting" in note and not re.search(r"approved by (?:mohamed|him)", note, re.I)
    shown = json.dumps(on_versions(plain(calc)))
    assert shown.count('"title": "calculator plan"') <= 1, "the work it went on from is still a line of its own"
    page = planpage.detail(plain(calc), "calculator-v2")
    what = [r["what"] for g in page["plain"]["groups"] for r in g["rows"]]
    assert "A window with buttons (piece 1 of 2)" in what and "A window with buttons (piece 2 of 2)" in what


def test_he_isnt_asked_between_a_runs_end_and_the_orchestrators_turn(calc, monkeypatch) -> None:
    """The record says it failed a moment before the orchestrator hears of it."""
    the_plan(calc)
    run = failed(calc)
    monkeypatch.setattr(waiting, "going_on", run.id)
    assert not waiting.listed(plain(calc)), "he was asked before the orchestrator had its turn"
    monkeypatch.setattr(waiting, "going_on", None)
    assert [i["kind"] for i in waiting.listed(plain(calc))] == ["failed"]


def test_a_turn_thats_over_leaves_the_next_ones_plan_alone(calc, monkeypatch) -> None:
    """The run ends while the orchestrator still has its turn about the part that failed: its turn about the run comes after."""
    the_plan(calc)
    run = failed(calc)
    srv, _ = several(calc, {})
    o, turns, asked = srv.orchestrator, [], []
    done = threading.Event()

    def turn_(batch) -> None:
        if not turns:
            o.wake("the plan ended", run.id, short="The plan ended")
        asked.append(waiting.listed(plain(calc)))
        turns.append(batch)
        if len(turns) == 2:
            done.set()
    monkeypatch.setattr(o, "_turn", turn_)
    o.wake("t2 failed", run.id, short="A part stopped")
    assert done.wait(10) and asked == [[], []], "he was asked between two of its turns"


def test_the_third_time_he_is_asked(calc) -> None:
    """Break 4 target."""
    the_plan(calc)
    s = plain(calc)
    for version in (1, 2):
        run = failed(calc, version)
        assert rework.carry_out(s, run, "t2", [{"tries": version + 1}], versions.STANDING).now == version + 1
    run = failed(calc, 3)
    srv, _ = several(calc, {})
    out = tool(srv, "rework", task="t2", pieces=[{"tries": 5}])
    assert not out.ok and "2 times without him" in out.text, "something bigger is wrong, and he wasn't asked"
    assert len(plans.versions(s, "calculator")) == 3
    assert [i["kind"] for i in waiting.listed(s)] == ["failed"]
    assert rework.carry_out(s, run, "t2", [{"tries": 5}], versions.ASKED).now == 4, "and his own choice always goes"


def test_with_ask_me_first_he_gets_it_side_by_side_and_what_he_gets_is_the_same(calc) -> None:
    the_plan(calc)
    failed(calc)
    versions.set_setting("alpha", "ways", "ask")
    srv, _ = several(calc, {})
    assert "asked first" in tool(srv, "rework", task="t2", pieces=PIECES).text
    (item,) = waiting.listed(plain(calc))
    out = tool(srv, "summarize", item=item["id"], headline="How should the work on the calculator's buttons go on?", why="It stopped before any of it was there.",
               options=[{"name": "In smaller pieces", "good": "Each piece is done and checked by itself", "but": "It may take a little longer", "work": {"task": "t2", "pieces": PIECES}},
                        {"name": "More time for it", "good": "It goes on just as it was", "but": "It may stop in the same place", "work": {"task": "t2", "pieces": [{"tries": 4}]}}])
    assert out.ok, out.text
    (item,) = waiting.listed(plain(calc))
    assert item["same"] == describe.SAME_RESULT and [o["extra"] for o in item["options"]] == [describe.EXTRA_WORK["small"], "None"]
    with client(srv) as c, tab(c) as (ws, _):
        srv.started.add("calculator-v2")  # what starting it does is the test above
        assert action(ws, item["options"][0]["do"], item["options"][0]["args"])["ok"]
    (made,) = rework.all_of("alpha")
    assert (made.who, made.now) == ("asked", 2) and waiting.listed(plain(calc)) == []
    assert "Mohamed chose it" in git(calc.alpha_repo, "log", "-1", "--format=%s")


def test_options_that_are_all_the_same_to_him_are_handled_when_he_wants_that(calc) -> None:
    the_plan(calc)
    failed(calc)
    srv, _ = several(calc, {})
    (item,) = waiting.listed(plain(calc))
    out = tool(srv, "summarize", item=item["id"], headline="How should the work on the calculator's buttons go on?", why="It stopped before any of it was there.",
               options=[{"name": "In smaller pieces", "good": "Each piece is done and checked by itself", "but": "It may take a little longer", "work": {"task": "t2", "pieces": PIECES}},
                        {"name": "More time for it", "good": "It goes on just as it was", "but": "It may stop in the same place", "work": {"task": "t2", "pieces": [{"tries": 4}]}}])
    assert out.ok, out.text
    assert [r.pieces for r in rework.all_of("alpha")] == [2] and waiting.listed(plain(calc)) == []


def test_only_he_changes_his_two_switches(calc) -> None:
    """Break 5 target: no tool, act or reply reaches either."""
    srv, _ = several(calc, {})
    for name, value in (("ways", "ask"), ("finished", "ask")):
        assert f"/{name}" in acts.MOHAMEDS
        assert name not in acts.ACTS and not [s for s in SPECS if name in (s["function"]["name"], *s["function"]["parameters"]["properties"])]
        before = versions.setting("alpha", name)
        for raw in ({"command": name, "args": {"value": value}}, {"command": f"/{name} {value}", "args": {}}):
            assert not tool(srv, "act", **raw).ok
        assert versions.setting("alpha", name) == before
    with client(srv) as c, tab(c) as (ws, _):
        assert action(ws, "ways", {"value": "ask"})["ok"]
        assert versions.setting("alpha", "ways") == "ask"
        ws.send_json({"v": 1, "type": "action", "id": "x", "name": "ways", "args": {"value": "always"}})
        assert until(ws, lambda m: m["type"] in ("error", "action_done"), timeout=10)["type"]
        assert versions.setting("alpha", "ways") == "ask"


@pytest.mark.as_shipped
def test_it_starts_on_handle_it_and_then_tell_me(calc) -> None:
    assert versions.setting("alpha", "ways") == "handle"
    switch = waiting.everything(plain(calc))["kept"]["switch"]
    assert (switch["label"], switch[switch["now"]], switch["ask"]) == ("When only the way of working changes", "Handle it, then tell me", "Ask me first")


def test_he_isnt_asked_while_the_orchestrator_is_looking_at_it_and_is_when_it_does_nothing(calc) -> None:
    the_plan(calc)
    run = failed(calc)
    srv, fake = several(calc, {})
    during: list = []
    fake.event = lambda said: during.append([i["kind"] for i in waiting.listed(plain(calc))])
    srv.orchestrator.wake("The plan failed", run.id, short="The plan stopped")
    deadline = time.monotonic() + 20
    while srv.orchestrator.busy() and time.monotonic() < deadline:
        time.sleep(0.02)
    assert during == [[]], "he was asked about something that was being handled"
    assert [i["kind"] for i in waiting.listed(plain(calc))] == ["failed"], "it was let go, and nobody asked him"

