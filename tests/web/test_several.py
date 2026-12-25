"""Several agents at once in the browser (commit 18c): their questions, each by its id; the meter; and a card's lint."""

from __future__ import annotations

import threading
from decimal import Decimal

import pytest
from core_conftest import git_commit_all, own, write_note, write_raw
from parallel import ByTask, Truth, writes
from test_loop import ASK, proj, turn  # noqa: F401  (proj is a fixture)
from fakes import reply_chunks
from test_parallel import CONF, plan, two  # noqa: F401  (two is a fixture)
from test_planrun import statuses
from web_helpers import TOKEN, client, make_server, tab, until

from daedalus.app import workspace
from daedalus.core import activity, lint, planruns
from daedalus.terminal import ledger
from daedalus.terminal.config import Config
from daedalus.terminal.meter import Reading, several_meter
from daedalus.terminal.pricing import rates

BEARER = {"authorization": f"Bearer {TOKEN}"}
TOML = ("write_code", {"rel_path": "pyproject.toml", "content": "[project]\nname = \"x\"\n"})


def run_it(ws) -> None:
    ws.send_json({"v": 1, "type": "action", "id": "r1", "name": "run", "args": {"plan": "mathx"}})


def finish(ws, seen=None) -> dict:
    return until(ws, lambda m: m["type"] == "action_done" and m["id"] == "r1", timeout=30, seen=seen)


def asked(ws, n: int, seen=None) -> dict[str, dict]:
    """The next ``n`` questions, by task."""
    out = {}
    for _ in range(n):
        m = until(ws, "confirm_request", timeout=30, seen=seen)
        out[m["task"]] = m
    return out


def several(w, scripts, runner=None):
    fake = ByTask(scripts)
    srv = make_server(w, fake)
    srv.app.runner = runner or Truth()
    return srv, fake


def test_an_answer_reaches_only_the_question_it_names(two) -> None:  # noqa: F811
    """Break 5 target: two check-ins open at once, answered in the other order, each with its own facts."""
    plan(two, t1={"files": ["src/a.py", "tests/conftest.py"], "max_iterations": 3},
         t2={"files": ["src/b.py", "pyproject.toml"], "max_iterations": 3})
    srv, fake = several(two, {"t1": [*turn(CONF, done="one"), *turn(*writes(a="A = 0"))], "t2": turn(TOML, done="two")})
    with client(srv) as c, tab(c) as (ws, _):
        c.get("/api/graph", headers=BEARER)
        run_it(ws)
        both = asked(ws, 2)
        assert set(both) == {"t1", "t2"} and both["t1"]["id"] != both["t2"]["id"]
        assert "tests/conftest.py" in str(both["t1"]["facts"]) and "pyproject.toml" not in str(both["t1"]["facts"])
        assert "pyproject.toml" in str(both["t2"]["facts"])
        assert "Backend" in both["t1"]["heading"] and "Tests" in both["t2"]["heading"]
        cards = {a["slug"]: a for a in workspace.agents(srv.app.session, questions=srv.ui.asking())["agents"]}
        assert cards["backend"]["asking"] and cards["tests"]["asking"]
        ws.send_json({"v": 1, "type": "confirm_response", "id": both["t2"]["id"], "answer": "s"})
        closed = until(ws, "confirm_done", timeout=10)
        assert closed["id"] == both["t2"]["id"], "the answer reached another agent's question"
        assert list(srv.ui.open) == [both["t1"]["id"]], "the other is still open"
        ws.send_json({"v": 1, "type": "confirm_response", "id": both["t1"]["id"], "answer": "c"})
        finish(ws)
    run = planruns.latest("alpha")
    assert statuses(run.id) == [("t1", "done", None), ("t2", "stopped", "checkin")]


def test_a_tab_that_takes_over_gets_every_open_question(two) -> None:  # noqa: F811
    plan(two, t1={"files": ["src/a.py", "tests/conftest.py"]}, t2={"files": ["src/b.py", "pyproject.toml"]})
    srv, _ = several(two, {"t1": turn(CONF), "t2": turn(TOML)})
    with client(srv) as c, tab(c) as (ws, _):
        run_it(ws)
        both = asked(ws, 2)
        with tab(c, take_over=True) as (ws2, _):
            again = asked(ws2, 2)
            assert {m["id"] for m in again.values()} == {m["id"] for m in both.values()}
            ws2.send_json({"v": 1, "type": "cancel"})  # Stop: every open question is declined
            until(ws2, lambda m: m["type"] == "status" and not m["busy"], timeout=30)
    run = planruns.latest("alpha")
    assert statuses(run.id) == [("t1", "stopped", "checkin"), ("t2", "stopped", "checkin")]
    assert run.status == "stopped" and not srv.ui.open


def waiting_items(ws, n: int = 1, seen=None) -> list[dict]:
    """The list that waits for him, once it has ``n`` items."""
    return until(ws, lambda m: m["type"] == "agents" and len(m["items"]) == n, timeout=30, seen=seen)["items"]


def test_an_agents_question_is_answered_in_place_while_the_other_goes_on(two) -> None:  # noqa: F811
    plan(two, t1={"max_iterations": 3})
    ask = [reply_chunks(tool_calls=[{"name": "ask", "args": ASK, "id": "q1"}])]
    srv, fake = several(two, {"t1": [*ask, *turn(*writes(a="A = 0"))], "t2": turn(*writes(b="B = 0"))})
    with client(srv) as c, tab(c) as (ws, _):
        c.get("/api/graph", headers=BEARER)
        run_it(ws)
        (q,) = waiting_items(ws)
        assert q["kind"] == "decision" and ASK["question"] in q["facts"][0] and "t1" in q["facts"][-1]
        ws.send_json({"v": 1, "type": "action", "id": "a1", "name": "answer", "args": {"id": q["id"], "text": "SQLite"}})
        finish(ws)
    run = planruns.latest("alpha")
    assert run.status == "done", (statuses(run.id), run.stop_text)
    (decision,) = [p for p in (two.alpha / "decisions").glob("*.md") if "sqlite-or-postgres" in p.name]
    assert "SQLite" in decision.read_text() and "SQLite" in fake.said_to("t1")


def test_tokens_stay_out_of_the_chat_and_lines_say_whose_they_are(two) -> None:  # noqa: F811
    plan(two)
    both = threading.Barrier(2)

    def gated(replies):
        return [lambda: (both.wait(10), replies[0])[1], *replies[1:]]

    srv, _ = several(two, {"t1": gated(turn(*writes(a="A = 0"))), "t2": gated(turn(*writes(b="B = 0")))})
    srv.app.orchestrator = None  # its own turns would go on after the last meter
    seen: list[dict] = []
    with client(srv) as c, tab(c) as (ws, _):
        run_it(ws)
        finish(ws, seen)
    assert not [m for m in seen if m["type"] in ("token", "message_done")], "two agents' words never mix in the chat"
    assert {(m["task"], m["label"]) for m in seen if m["type"] == "tool_call"} == {
        ("t1", "→ write_code src/a.py"), ("t2", "→ write_code src/b.py")}
    work = [m["data"] for m in seen if m["type"] == "run_progress" and m["kind"] in ("task", "iteration_start", "iteration")]
    assert {(d["task"], d["agent"]) for d in work} == {("t1", "backend"), ("t2", "tests")}
    meters = [m for m in seen if m["type"] == "meter"]
    total = ledger.totals(session_id=srv.app.session_id).cost_usd
    reserve = 8000 * float(rates("deepseek-flash", ledger.utc_now())["output"])  # doubled at peak hours
    assert max(m["session_usd"] for m in meters) < reserve, "a running call's reserved worst case is never shown as spent"
    assert meters[-1]["session_usd"] == pytest.approx(total) and not meters[-1]["approx"]


def test_the_meter_adds_up_every_running_call(state_root) -> None:
    def reserve():
        return ledger.reserve(session_id="s", model="deepseek-flash", when=ledger.utc_now(), peak=False, input_tokens=10,
                              max_tokens=10, worst_case=Decimal("0.25"), session_cap=1.0, daily_cap=3.0)

    one = reserve()
    reserve()
    assert ledger.totals(session_id="s").cost_usd == pytest.approx(0.5), "the caps count both in full"
    base, today = ledger.settled("s")
    assert (base.cost_usd, today) == (0, 0)
    live = [Reading(True, 0, None, n, 0, 0.001 * n, 0.0, "off-peak") for n in (10, 20)]
    m = several_meter(Config(), base, today, live)
    assert (m.output_tokens, m.session_usd, m.approx) == (30, pytest.approx(0.03), True)
    ledger.cancel(one)
    assert ledger.totals(session_id="s").cost_usd == pytest.approx(0.25)


def test_a_tasks_copy_says_what_it_is(two) -> None:  # noqa: F811
    from daedalus.app import panels
    from test_parallel import _held_t2

    _held_t2(two)
    rows = {w["slug"]: w for w in panels.worktrees_view(two.session)["worktrees"]}
    assert rows["plan-mathx-v1"]["task"] is None and rows["plan-mathx-v1--t2"]["task"] == "t2"
    assert rows["plan-mathx-v1--t2"]["line"].endswith("t2's own copy, which joins mathx-v1 when it's done")


# A card's lint is its own ------------------------------------------------------------------------------------

def test_a_cards_lint_covers_only_its_own_files(gworld) -> None:
    """Break 10 target."""
    write_raw(gworld.alpha_repo, "src/a.py", "")
    write_raw(gworld.alpha_repo, "tests/test_a.py", "")
    write_note(gworld.alpha, "concepts/code.md", "concept", "# Code\n\n[[nowhere-at-all]]\n", code=["src/a.py"])
    write_note(gworld.alpha, "concepts/tests.md", "concept", "# Tests\n\n[[storage-engine]]\n",
               code=["tests/test_a.py", "tests/not_yet.py"])
    write_note(gworld.alpha, "concepts/none.md", "concept", "# None\n\n[[nowhere-either]]\n")
    own(gworld, "backend", ["src/**"])
    own(gworld, "tests", ["tests/**"])
    git_commit_all(gworld.alpha_repo)
    found = lint.about_code(gworld.session.registry, "alpha")
    cards = {a["slug"]: a["lint"] for a in workspace.agents(gworld.session, lint=found)["agents"]}
    assert cards["orchestrator"] == ""
    # The world's own components/usgs-fetcher.md names src/fetch.py, which isn't there: backend's warning.
    assert (cards["backend"], cards["tests"]) == ("Lint: 1 error, 1 warning", "Lint: 1 warning")


def test_a_working_agents_lint_covers_its_tasks_files(two) -> None:  # noqa: F811
    own(two, "backend", ["src/**"])
    p = plan(two)
    run = planruns.create(plan_change_id=p.id, project="alpha", slug="mathx", version=1, branch="b", worktree_path="/w",
                          wt_slug="plan-mathx-v1", task_rows=[("t1", "task t1"), ("t2", "task t2")])
    found = [("error", ("src/a.py",)), ("error", ("src/b.py",)), ("error", ("src",))]
    with planruns.claim("alpha", run.id):
        planruns.set_run(run.id, "running")
        planruns.set_task(run.id, "t1", status="running")
        assert "2 errors" in workspace.agents(two.session, lint=found)["agents"][1]["lint"], "src/a.py, and its folder"
        planruns.set_task(run.id, "t1", status="done")
        assert "3 errors" in workspace.agents(two.session, lint=found)["agents"][1]["lint"], "idle: everything it owns"


def test_the_orchestrator_counts_only_while_its_chat_answers(gworld) -> None:
    with activity.acting("orchestrator", gworld.session, plan_run="r1"), \
            activity.action(gworld.session, "run", "command", "pytest -q"):
        assert workspace.agents(gworld.session)["count"].startswith("0 of")
    with activity.acting("orchestrator", gworld.session), activity.action(gworld.session, "search", "folder", "alpha:"):
        assert workspace.agents(gworld.session)["count"].startswith("1 of")
