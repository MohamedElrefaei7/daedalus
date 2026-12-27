"""Commit 19c: one list for Mohamed. Its facts come from the records, an item is there at once, and only he settles one."""

from __future__ import annotations

import asyncio
import json
import threading

import pytest
from core_conftest import git
from parallel import writes
from test_loop import LESSON, plain, proj, turn  # noqa: F401  (proj is a fixture)
from test_orchestrator import open_question, tool
from test_parallel import CONF, plan, two  # noqa: F401  (two is a fixture)
from test_planrun import RED, UI, Runner, make_plan, pytest_out, runner_for, task
from test_several import BEARER, finish, run_it, several, waiting_items
from fakes import FakeDeepSeek, reply_chunks
from web_helpers import agents_when, action, client, make_server, spy_registry, tab, until

from daedalus.app import describe, waiting, workspace
from daedalus.core import activity, freenotes, items, messages, planruns, queue, tools
from daedalus.mcp_server import build_server

NOTE = ("---\ntype: concept\nstatus: draft\nrelated: [\"[[storage-engine]]\"]\nshared_refs: []\nproject_refs: []\nsource: deepseek\n---\n"
        "# Rows\n\nOne row per reading.\n")
LESSON_NOTE = ("---\ntype: lesson\nstatus: draft\nrelated: []\nshared_refs: []\nproject_refs: [\"[[storage-engine]]\"]\n"
               "source: deepseek\ncreated: 2026-12-24\napplies_to: [testing]\n---\n# {title}\n\nWrite the test first.\n")


def a_run(w, status: str, text: str | None = None) -> planruns.PlanRun:
    """An older plan's run, with one commit on its branch that isn't merged."""
    ahead = git(w.alpha_repo, "commit-tree", "HEAD^{tree}", "-p", "HEAD", "-m", "work").strip()
    git(w.alpha_repo, "branch", "agent/plan-old-v1", ahead)
    run = planruns.create(plan_change_id=queue.new_id(), project="alpha", slug="old", version=1, branch="agent/plan-old-v1",
                          worktree_path=str(w.alpha_repo), wt_slug="plan-old-v1", task_rows=[("t1", "Add x")])
    if status != "pending":
        planruns.set_run(run.id, status, text=text)
    return planruns.get(run.id)


def mcp(w, name: str, **args):
    from fastmcp import Client

    state = w.root / "state.json"
    state.write_text(json.dumps({"active": "alpha", "pulled": []}))

    async def go():
        async with Client(build_server(w.registry_path, state, w.root / "none.toml")) as c:
            r = await c.call_tool(name, args, raise_on_error=False)
            return r.is_error, "\n".join(x.text for x in r.content) if r.is_error else r.structured_content

    return asyncio.run(go())


# At once, whatever the orchestrator does -------------------------------------------------------------------------

def test_an_item_is_there_before_its_summary(two) -> None:  # noqa: F811
    """Break 6 target: every kind of item, while the orchestrator hasn't said a word."""
    plan(two, t1={"files": ["src/a.py", "tests/conftest.py"], "max_iterations": 3})
    srv, fake = several(two, {"t1": turn(CONF), "t2": turn(*writes(b="B = 0"))})
    stuck = threading.Event()
    fake.event = lambda told: stuck.wait(30) and None
    q = items.hand_over(open_question(two))
    p = tools.propose_lesson(plain(two), "inbox/a.md", LESSON_NOTE.format(title="A"), "deepseek", "a lesson")
    items.add("alpha", items.PRACTICE, p.id)
    done = a_run(two, "done", "the full suite passed (3 passed)")
    try:
        with client(srv) as c, tab(c) as (ws, _):
            c.get("/api/graph", headers=BEARER)
            assert {"decision", "practice", "merge"} <= {i["kind"] for i in waiting.listed(plain(two))}, "an item waits for its summary"
            run_it(ws)
            got = {i["kind"]: i for i in waiting_items(ws, 4)}
            assert set(got) == {"decision", "practice", "merge", "checkin"}, "an item waits for its summary"
            assert all(i["summary"] == "" and i["facts"] for i in got.values())
            assert "tests/conftest.py" in str(got["checkin"]["facts"]) and q.text in got["decision"]["facts"][0]
            assert "Write the test first." in got["practice"]["facts"][-1]
            assert got["merge"]["buttons"][0]["args"] == {"slug": done.wt_slug}
            assert got["checkin"]["confirm"]["choices"] == ["c", "r", "s"]
            ws.send_json({"v": 1, "type": "confirm_response", "id": got["checkin"]["confirm"]["id"], "answer": "s"})
            agents_when(ws, lambda m: "checkin" not in {i["kind"] for i in m["items"]}, timeout=30, seen=(seen := []))
            stuck.set()
            if not any(m["type"] == "action_done" for m in seen):
                finish(ws)
    finally:
        stuck.set()


def test_after_a_minute_an_item_says_it_has_no_summary(two) -> None:  # noqa: F811
    items.hand_over(open_question(two))
    (now,) = waiting.listed(plain(two))
    assert now["summary_note"] == describe.SUMMARY_WRITING
    with queue.connect() as con:
        con.execute("UPDATE items SET created_at = '2026-01-01T00:00:00.000Z'")
    (now,) = waiting.listed(plain(two))
    assert now["summary_note"] == describe.SUMMARY_NONE


# What the orchestrator can't do to the list -----------------------------------------------------------------------

def test_the_list_keeps_every_item_and_every_question(two) -> None:  # noqa: F811
    """Break 7 target."""
    srv, _ = several(two, {})
    first, second = (open_question(two, t, asker=a) for t, a in (("Print 0?", "backend"), ("What exit code?", "tests")))
    out = tool(srv, "escalate", questions=[first.id, second.id], title="What an empty list does", summary="One thing about the empty list.")
    assert out.ok, out.text
    other = items.hand_over(open_question(two, "Which database?"))
    assert tool(srv, "order", items=[other.item]).ok
    listed = waiting.listed(plain(two))
    assert [i["id"] for i in listed] == [other.item, out.result["item"]], "the orchestrator dropped an item"
    facts = "\n".join(listed[1]["facts"])
    assert "Print 0?" in facts and "What exit code?" in facts, "a question is hidden inside its group"
    assert not tool(srv, "order", items=["nope"]).ok


def test_the_facts_are_the_records_whatever_the_summary_says(two) -> None:  # noqa: F811
    """Break 8 target."""
    srv, _ = several(two, {})
    a_run(two, "done", "2 failed, 3 passed")
    (item,) = waiting.listed(plain(two))
    assert tool(srv, "summarize", item=item["id"], summary="All tests pass.").ok
    (after,) = waiting.listed(plain(two))
    assert after["summary"] == "All tests pass."
    assert "Tests: 2 failed, 3 passed" in after["facts"], "the summary took the place of the facts"
    assert after["facts"] == item["facts"], "the summary changed the facts"
    assert not tool(srv, "summarize", item=item["id"], summary="x" * 401).ok


# One answer, everyone who asked --------------------------------------------------------------------------------------

def test_one_answer_reaches_every_agent_in_the_group(two) -> None:  # noqa: F811
    """Break 9 target."""
    from daedalus.core import accept

    asked = [open_question(two, f"What does {a} do with an empty list?", asker=a) for a in ("backend", "tests")]
    made = items.escalate("alpha", [m.id for m in asked], "The empty list.")
    with activity.mohamed():
        accept.answer_message(plain(two), made.id, "Exit 1")
    now = [messages.get(m.id) for m in asked]
    assert [m.answer for m in now] == ["Exit 1", "Exit 1"], "an agent in the group never got the answer"
    assert not items.waiting("alpha")


# Claude's suggestions ------------------------------------------------------------------------------------------------

def test_claude_suggests_and_mohamed_decides(two) -> None:  # noqa: F811
    """Break 10 target, through the server's own actions and daedalus-mcp."""
    srv, _ = several(two, {})
    m = items.hand_over(open_question(two))
    decided = lambda: sorted(p.name for p in (two.alpha / "decisions").glob("*.md"))  # noqa: E731
    before = decided()
    bad, text = mcp(two, "suggest_answer", id=m.item, text="Exit 1")
    assert bad and "open_questions" in text, "nothing is saved for it yet"
    with client(srv) as c, tab(c) as (ws, _):
        assert action(ws, "ask_claude", {"id": m.item})["ok"]
        assert "1 saved for you" in str(mcp(two, "read_context")[1])
        (saved,) = mcp(two, "open_questions")[1]["questions"]
        assert saved["id"] == m.item and saved["questions"][0]["text"] == m.text
        assert not mcp(two, "suggest_answer", id=m.item, text="Exit 1,\nand say why.")[0]
        assert messages.get(m.id).status == messages.WAITING, "Claude's suggestion freed the agent"
        assert decided() == before and items.get(m.item).open, "Claude's suggestion settled the decision"
        assert "saved for you" not in str(mcp(two, "read_context")[1])
        (item,) = waiting.listed(plain(two))
        assert item["claude"] == "Exit 1,\nand say why."
        (use,) = item["buttons"]
        assert action(ws, use["name"], use["args"], aid="a2")["ok"]
    assert messages.get(m.id).answer == "Exit 1,\nand say why." and len(decided()) == len(before) + 1


# Merges ----------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("status", ["pending", "running", "stopped", "failed"])
def test_a_merge_waits_for_him_only_when_its_plan_is_done(two, status) -> None:  # noqa: F811
    """Break 11 target."""
    run = a_run(two, status)
    items.add("alpha", items.MERGE, run.id, run.id)  # even one that was added too early
    assert not [i for i in waiting.listed(plain(two)) if i["kind"] == "merge"], f"a plan that's {status} asks to be merged"


def test_a_merge_item_added_while_the_list_is_read_stays(two, monkeypatch) -> None:  # noqa: F811
    """The plan ends, and another thread adds its item, after this one read the runs. An item that's settled never comes
    back, so it judges by the run as it is now (found while building commit 22.0)."""
    run, real = a_run(two, "running"), items.standing

    def meanwhile(*a):
        planruns.set_run(run.id, "done")
        items.add("alpha", items.MERGE, run.id, run.id)
        return real(*a)

    with monkeypatch.context() as m:
        m.setattr(items, "standing", meanwhile)
        waiting.sync(plain(two))
    assert [i["kind"] for i in waiting.listed(plain(two))] == ["merge"], "the plan's merge item is gone for good"


# The daily cap (commit 22.0) ---------------------------------------------------------------------------------------------

def test_the_cap_that_stops_a_run_is_one_item_and_only_he_raises_it(proj, fake) -> None:
    from daedalus.app import acts
    from daedalus.terminal import ledger
    from daedalus.terminal.config import load_config

    make_plan(proj, task("t1", budget_usd=0.5))
    path = proj.root / "config.toml"
    path.write_text("daily_cap = 0.01\n")
    cfg = load_config(path).at(proj.alpha_repo)
    run = runner_for(proj, fake, UI(), Runner(), cfg=cfg).run("mathx")
    assert (run.status, run.stop_reason) == ("stopped", "daily_cap")
    (item,) = waiting.listed(plain(proj), cfg=cfg)
    facts = "\n".join(item["facts"])
    assert (item["kind"], item["heading"], item["buttons"]) == ("cap", describe.CAP_HEADING, []), "nothing here raises the cap"
    for said in ("Spent today: $0.00 of $0.01", "the plan “mathx plan” (t1)", "midnight, your time", str(path), "daily_cap ="):
        assert said in facts, said
    path.write_text("daily_cap = 0.30\n")  # he raises it: less than the task's budget is enough (commit 22g)
    (item,) = waiting.listed(plain(proj), cfg=cfg)
    assert item["heading"] == describe.CAP_FREE
    assert [(b["name"], b["args"]) for b in item["buttons"]] == [("resume", {"plan": "mathx-v1"})]
    fake.responses += [*turn(("write_code", {"rel_path": "tests/test_x.py", "content": "def test_x():\n    pass\n"}))]
    runner_for(proj, fake, UI(), Runner(RED, RED, pytest_out(passed=2), pytest_out(passed=2)), cfg=cfg).run("mathx")
    assert [i["kind"] for i in waiting.listed(plain(proj), cfg=cfg)] == ["merge"], "it went on, so the cap's item is gone"
    assert not [a for a in acts.ACTS if "cap" in a.split("_")], "DeepSeek can't raise it"
    assert ledger.CapExceeded("daily", 1.0, 1.0, 0.01).cap == "daily"


def test_a_finished_plan_is_merged_from_the_list(two) -> None:  # noqa: F811
    plan(two)
    note = ("write_note", {"rel_path": "concepts/rows.md", "content": NOTE, "summary": "what a row is"})
    srv, _ = several(two, {"t1": turn(note, *writes(a="A = 0")), "t2": turn(*writes(b="B = 0"))})
    with client(srv) as c, tab(c) as (ws, _):
        c.get("/api/graph", headers=BEARER)
        run_it(ws)
        finish(ws)
        (item,) = waiting_items(ws)
        facts = "\n".join(item["facts"])
        assert item["kind"] == "merge" and "2 of 2 tasks done" in facts and "src/a.py" in facts
        assert "concepts/rows.md" in facts and "Answered without you: nothing" in facts
        assert "Tests: the full suite passed" in facts
        (merge,) = item["buttons"]
        seen: list[dict] = []  # the list can empty before the action is said to be done
        assert action(ws, merge["name"], merge["args"], aid="m1", seen=seen)["ok"]
        if not any(m["type"] == "agents" and not m["items"] for m in seen):
            agents_when(ws, lambda m: not m["items"], timeout=30)
    run = planruns.latest("alpha")
    assert run.merged_sha and git(two.alpha_repo, "show", "HEAD:src/a.py").strip() == "A = 0"
    assert [i.status for i in items.of_plan(run.id, items.MERGE)] == ["done"]


# Shared practices ----------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("keep", [True, False])
def test_a_lesson_is_kept_or_not_from_the_list(two, keep) -> None:  # noqa: F811
    srv, _ = several(two, {})
    p = tools.propose_lesson(plain(two), "inbox/tests-first.md", LESSON_NOTE.format(title="Tests first"), "deepseek", "x")
    items.add("alpha", items.PRACTICE, p.id)
    (item,) = waiting.listed(plain(two))
    yes, no = item["buttons"]
    with client(srv) as c, tab(c) as (ws, _):
        done = action(ws, *((b := yes if keep else no)["name"], b["args"]))
        assert done["ok"], done["html"]
    kept = two.shared / "lessons/tests-first.md"
    assert kept.exists() == keep and not (two.shared / "inbox/tests-first.md").exists()
    assert not keep or "status: accepted" in kept.read_text()
    assert queue.get(p.id).status == ("applied" if keep else "rejected") and not waiting.listed(plain(two))


def test_a_plan_brings_him_three_lessons_at_most(proj, fake) -> None:  # noqa: F811
    from test_loop import UI, Runner, lessons_reply, make_loop, pytest_out

    loop = make_loop(proj, fake, UI(), Runner())
    state = {"project": "alpha", "goal_slug": "x", "run_id": "r", "plan_run": "run1", "task_id": "t1", "limit_budget": 1.0}
    for n in range(2):
        fake.responses += [lessons_reply(*({**LESSON, "file": f"l{n}{k}.md", "title": f"Lesson {n}{k}"} for k in range(2)))]
        loop_lessons(loop, state)
    assert len(items.of_plan("run1", items.PRACTICE)) == 3


def loop_lessons(loop, state) -> None:
    loop._read_log = lambda *_a: "it failed, then it passed"
    loop.lessons({**state, "iterations": [{"nn": 1, "n": 1, "exit_code": 1, "done": False, "guards": [{}]},
                                          {"nn": 2, "n": 2, "exit_code": 0, "done": True, "guards": [{}]}]})


def test_a_lesson_he_kept_is_taken_back_and_no_agent_gets_it_again(two) -> None:  # noqa: F811  commit 23.0, break 2
    from daedalus.terminal.agent import Agent
    from daedalus.terminal.config import Config

    srv, _ = several(two, {})
    p = tools.propose_lesson(plain(two), "inbox/tests-first.md", LESSON_NOTE.format(title="Tests first"), "deepseek", "x")
    items.add("alpha", items.PRACTICE, p.id)
    fake = FakeDeepSeek()
    working = Agent(plain(two), fake.client(), Config(), "s1")

    def given() -> str:  # what its next call carries
        fake.responses.append(reply_chunks("ok"))
        working.turn("go on")
        return json.loads(fake.requests[-1].content)["messages"][0]["content"]

    assert "Write the test first." not in given()
    with client(srv) as c, tab(c) as (ws, _):
        assert action(ws, "promote", {"id": p.id})["ok"]
        (row,) = waiting.kept(plain(two))["rows"]
        assert (row["title"], row["fresh"], row["button"]) == ("Tests first", True, "Take it back") and not waiting.listed(plain(two))
        assert "Write the test first." in given(), "agents aren't given a lesson he kept"
        assert action(ws, "takeback", {"ref": row["ref"]}, aid="a2")["ok"]
        assert "Write the test first." not in given(), "a lesson he took back is still in an agent's next call"
        again = action(ws, "takeback", {"ref": row["ref"]}, aid="a3")
        assert not again["ok"] and "accepted, so agents" in again["html"]
        assert not action(ws, "takeback", {"ref": "alpha:decisions/x.md"}, aid="a4")["ok"]
    note = (two.shared / "lessons/tests-first.md").read_text()
    assert "status: superseded" in note and "Mohamed took this back on" in note, "nothing keeps a record of it"
    assert "take back: lessons/tests-first.md" in git(two.shared, "log", "-1", "--format=%s") and not git(two.shared, "status", "--porcelain")
    assert waiting.kept(plain(two))["rows"] == []


# Undo, from the agent's window -------------------------------------------------------------------------------------------------

def test_a_note_is_undone_from_its_agents_window(two) -> None:  # noqa: F811
    place = messages.Place("alpha", "backend", "r1", 1)
    with activity.acting("backend"):
        first = freenotes.write_note(plain(two), place, "concepts/rows.md", NOTE, "what a row is")
        second = freenotes.write_note(plain(two), place, "concepts/cols.md", NOTE, "what a column is")
    window = lambda: [e for e in workspace.transcript(plain(two), "backend")["messages"] if "rows" in e["label"]]  # noqa: E731
    (entry,) = window()
    assert entry["undo"] == first.change_id and entry["label"].startswith("Wrote")
    path = two.alpha / "concepts/cols.md"
    path.write_text(path.read_text() + "\nHis line.\n")
    srv, _ = several(two, {})
    with client(srv) as c, tab(c) as (ws, _):
        assert action(ws, "undo", {"id": first.change_id})["ok"]
        refused = action(ws, "undo", {"id": second.change_id}, aid="a2")
        assert not refused["ok"] and "has changed since" in refused["html"] and "+His line." in refused["html"]
    (entry,) = window()
    assert entry["undo"] is None and entry["lines"][0]["text"] == "You undid this"
    from daedalus.app import panels

    assert panels.note(plain(two), "alpha:concepts/cols.md")["undo"] is None, "he changed it since, so Undo can't take it back"
    assert not (two.alpha / "concepts/rows.md").exists() and "His line." in path.read_text()


def test_a_note_is_marked_as_checked_from_the_drawer(two) -> None:  # noqa: F811
    """Commit 21: the button is bound to the text he was shown, and runs its command through the registry."""
    with activity.acting("backend"):
        freenotes.write_note(plain(two), messages.Place("alpha", "backend", "r1", 1), "concepts/rows.md", NOTE, "what a row is")
    registry, calls = spy_registry()
    with client(make_server(two, FakeDeepSeek(), registry=registry)) as c, tab(c) as (ws, _):
        note = lambda: c.get("/api/note?ref=alpha:concepts/rows.md", headers=BEARER).json()  # noqa: E731
        shown = note()["unchecked"]
        assert note()["undo"]["text"].startswith("Backend made the last change")
        assert shown["text"] == "Backend wrote or changed this note. You haven't checked it."
        for args in ({"ref": "alpha:concepts/rows.md"}, {"ref": "alpha:concepts/rows.md", "seen": "yes"},
                     {"ref": "--x", "seen": shown["seen"]}):
            assert not action(ws, "checked", args, aid="bad")["ok"]
        assert calls == [], "a refused action reached the command"
        assert action(ws, "checked", {"ref": "alpha:concepts/rows.md", "seen": shown["seen"]})["ok"]
        assert calls == [("/checked", f"alpha:concepts/rows.md {shown['seen']}")] and note()["unchecked"] is None
