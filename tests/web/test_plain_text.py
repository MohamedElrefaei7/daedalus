"""Commit 23d, break 9: what Mohamed reads. One plan in each state, then one decision of each kind.

★ The expected text is here in full, so he can read it without running anything. ``○`` is an option and ``●`` the one that's picked,
``[ ]`` is a button, ``▸`` is closed until he opens it, ``▭`` is a field he can write in."""

from __future__ import annotations

import datetime as dt
import json
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from core_conftest import approve_first, git
from plain_page import item_text, need_text, plan_text
from test_loop import plain, proj  # noqa: F401  (a fixture)
from test_orchestrator import open_question, tool
from test_parallel import two  # noqa: F401  (a fixture)
from test_planrun import task
from test_several import several
from test_waiting_list import LESSON_NOTE

from daedalus.app import planpage, versioncontrol, waiting
from daedalus.core import items, messages, planning, planruns, plans, queue, tools

TRIPS = {
    "title": "Saved trips",
    "summary": "Riders save a trip once and see it every time they open the app.",
    "spec": "[[spec]]",
    "decisions": [{"category": "data_source", "choice": "keep trips in SQLite", "basis": "[[storage-engine]]"},
                  {"category": "schema", "choice": "a trip row holds two stop ids", "basis": "new"}],
    "choices": [{"decision": 2, "question": "What does a saved trip keep?", "options": [
        {"name": "Only the two stops", "good": "It's always right, whenever it's opened.", "but": "Riders pick the time again.", "changes_tasks": False},
        {"name": "The stops and the time", "good": "Opens on the usual trip.", "but": "It's wrong once the timetable changes.", "changes_tasks": True},
        {"name": "The stops, with a name", "good": "Easier to find among many.", "but": "One more thing to type.", "changes_tasks": False}],
        "suggested": {"why": "You keep readings the same way: only what never goes stale.", "basis": "[[storage-engine]]"}}],
    "leaves_alone": "Searching for a trip works as it did.",
    "not_included": ["Sharing a saved trip", "Reminders before a trip"],
    "tasks": [
        task("t1", summary="trips table and TripStore", adds="A place to keep saved trips", source=["choice: 2"], files=["src/a.py"], red_test=["tests/test_a.py::test_a"], done_when="pytest -q tests/test_a.py", budget_usd=0.1),
        task("t2", summary="GET /trips", adds="A list of saved trips on the first screen", source=["choice: 2"], after=["t1"], files=["src/c.py"], red_test=["tests/test_a.py::test_a"], budget_usd=0.1),
        task("t3", agent="tests", summary="cover TripStore", adds="Checks that a saved trip comes back the same", source=["unseen"], after=["t1"], files=["src/b.py"], red_test=["tests/test_b.py::test_b"], budget_usd=0.05),
        task("t4", summary="wire the save button", adds="A save button on every trip", source=["choice: 2"], after=["t2", "t3"], files=["src/d.py"], red_test=["tests/test_a.py::test_a"], budget_usd=0.05)]}


def trips(w, approve: bool = True, **more) -> queue.Proposal:
    fm = {**json.loads(json.dumps(TRIPS)), **more}
    p = plans.submit(plain(w), "claude", "saved-trips", fm, "Why it's shaped this way.", daily_cap=1.0, plain_words=True).proposal
    if approve:
        approve_first(plain(w), p.id)
    return p


def a_run(w, p, status: str, *tasks: tuple[str, str], reason: str | None = None, text: str | None = None) -> planruns.PlanRun:
    """The plan's run as the records would hold it, with one commit on its branch that isn't merged."""
    path = w.root / "trips-wt"
    git(w.alpha_repo, "worktree", "add", "-q", "-b", "agent/plan-saved-trips-v1", str(path))
    (path / "src/a.py").write_text("A = 'trips'\n")
    git(path, "commit", "-qam", "work")
    (queue.STATE_ROOT / "worktrees.json").write_text(json.dumps({"alpha": {"plan-saved-trips-v1": {
        "slug": "plan-saved-trips-v1", "project": "alpha", "path": str(path), "branch": "agent/plan-saved-trips-v1", "base": "0"}}}))
    run = planruns.create(plan_change_id=p.id, project="alpha", slug="saved-trips", version=1, branch="agent/plan-saved-trips-v1",
                          worktree_path=str(path), wt_slug="plan-saved-trips-v1", task_rows=[(t["id"], t["summary"]) for t in TRIPS["tasks"]])
    now_(run, status, *tasks, reason=reason, text=text)
    return planruns.get(run.id)


def now_(run, status: str, *tasks: tuple[str, str], reason: str | None = None, text: str | None = None) -> None:
    for tid, state in tasks:
        planruns.set_task(run.id, tid, status=state, iterations=2 if state == "failed" else 1, stop_reason=reason if state == "stopped" else None)
    planruns.set_run(run.id, status, reason=reason, text=text)


@contextmanager
def running(w):
    """At work: t1 is done, t2 and t3 go on. A run nobody holds isn't running, whatever its row says."""
    run = a_run(w, trips(w), "stopped", ("t1", "done"))
    with planruns.claim("alpha", run.id):
        now_(run, "running", ("t2", "running"), ("t3", "running"))
        yield run


DONE = [(t["id"], "done") for t in TRIPS["tasks"]]
SUITE = "the full suite passed (214 passed)"


def page(w) -> str:
    return plan_text(planpage.detail(plain(w), "saved-trips-v1"))


def item(w, prompts=None, kind=None, **kw) -> str:
    (one,) = [i for i in waiting.listed(plain(w), prompts, **kw) if kind in (None, i["kind"])]
    return item_text(one)


def same(shown: str, expected: str) -> None:
    assert shown.strip() == expected.strip()


# A plan, in each state --------------------------------------------------------------------------------------------------
# What it follows and what it leaves alone are the same in every state after his approval, so they're here once.

LEAVES = """
What it leaves alone
  Searching for a trip works as it did.
  Not part of this plan:
  - Sharing a saved trip
  - Reminders before a trip
"""
FOLLOWS = """
Your decisions it follows
  - Keep trips in SQLite
  - What does a saved trip keep? Only the two stops
"""


def test_a_plan_that_waits_for_his_approval(two) -> None:
    trips(two, approve=False)
    same(page(two), """
WAITING FOR YOUR APPROVAL
Saved trips
Riders save a trip once and see it every time they open the app.

What it adds, and who does it
  First
    Backend: A place to keep saved trips
  Then, at the same time
    Backend: A list of saved trips on the first screen
    Tests: Checks that a saved trip comes back the same
  Last
    Backend: A save button on every trip

One choice for you
  What does a saved trip keep?
  ○ Only the two stops   (I'd pick this)
      You keep readings the same way: only what never goes stale.  [Open it]
      You get: It's always right, whenever it's opened.
      You give up: Riders pick the time again.
      Extra work: None
  ○ The stops and the time
      You get: Opens on the usual trip.
      You give up: It's wrong once the timetable changes.
      Extra work: Big. The plan goes back to Claude first
  ○ The stops, with a name
      You get: Easier to find among many.
      You give up: One more thing to type.
      Extra work: None

Your decisions it follows
  - Keep trips in SQLite
""" + LEAVES + """
▸ More detail
[Approve and start] [Ask for changes] Up to $0.30
""")


HEAD = """
Saved trips
Riders save a trip once and see it every time they open the app.
"""
ALL_ADDED = """
What it adds, and how far it is
  Added
    Backend: A place to keep saved trips  (Done)
    Backend: A list of saved trips on the first screen  (Done)
    Tests: Checks that a saved trip comes back the same  (Done)
    Backend: A save button on every trip  (Done)
"""


def test_a_plan_he_approved_that_hasnt_started(two) -> None:
    trips(two)
    same(page(two), "NEEDS YOU" + HEAD + """You approved it. It hasn't started.

What it adds, and who does it
  First
    Backend: A place to keep saved trips
  Then, at the same time
    Backend: A list of saved trips on the first screen
    Tests: Checks that a saved trip comes back the same
  Last
    Backend: A save button on every trip
""" + FOLLOWS + LEAVES + """
[Run]
▸ More detail
[Ask for changes] Up to $0.30
""")


def test_a_plan_thats_running(two) -> None:
    with running(two):
        same(page(two), "IN PROGRESS" + HEAD + """1 of 4 parts is done. Backend is on “A list of saved trips on the first screen”; Tests is on “Checks that a saved trip comes back the same”.

What it adds, and how far it is
  First
    Backend: A place to keep saved trips  (Done)
  Then, at the same time
    Backend: A list of saved trips on the first screen  (Working)
    Tests: Checks that a saved trip comes back the same  (Working)
  Last
    Backend: A save button on every trip  (Not started)
""" + FOLLOWS + LEAVES + """
▸ More detail
Less than a minute and $0.00 so far, up to $0.30
""")


def test_a_running_plan_with_a_question_for_him(two) -> None:
    with running(two) as run:
        asked(two, run)
        same(page(two), "NEEDS YOU" + HEAD + """1 of 4 parts is done. Something waits for your answer.

What it adds, and how far it is
  First
    Backend: A place to keep saved trips  (Done)
  Then, at the same time
    Backend: A list of saved trips on the first screen  (Waiting for you)
    Tests: Checks that a saved trip comes back the same  (Working)
  Last
    Backend: A save button on every trip  (Not started)
""" + FOLLOWS + LEAVES + """
▸ More detail
Less than a minute and $0.00 so far, up to $0.30
""")


def test_a_plan_that_stopped_at_the_daily_cap(two) -> None:
    a_run(two, trips(two), "stopped", ("t1", "done"), ("t2", "stopped"), ("t3", "stopped"), reason="daily_cap")
    same(page(two), "NEEDS YOU" + HEAD + """1 of 4 parts is done. Stopped at the daily cap.

What it adds, and how far it is
  Added
    Backend: A place to keep saved trips  (Done)
  Stopped
    Backend: A list of saved trips on the first screen  (Paused: today's cap is used up)
    Tests: Checks that a saved trip comes back the same  (Paused: today's cap is used up)
  Not started
    Backend: A save button on every trip
""" + FOLLOWS + LEAVES + """
[Resume]
▸ More detail
[Ask for changes] Less than a minute and $0.00 so far, up to $0.30
""")


def failed(w) -> planruns.PlanRun:
    return a_run(w, trips(w), "failed", ("t1", "done"), ("t2", "failed"), ("t3", "done"), reason="needs_revision", text="t2 failed")


def test_a_plan_that_failed(two) -> None:
    failed(two)
    same(page(two), "SOMETHING WENT WRONG" + HEAD + """2 of 4 parts are done. It stopped, and can't go on as it is.

What it adds, and how far it is
  Added
    Backend: A place to keep saved trips  (Done)
    Tests: Checks that a saved trip comes back the same  (Done)
  Stopped
    Backend: A list of saved trips on the first screen  (Stopped after 2 tries)
  Not started
    Backend: A save button on every trip
""" + FOLLOWS + LEAVES + """
▸ More detail
[Ask for changes] Less than a minute and $0.00 so far, up to $0.30
""")


def test_a_plan_thats_ready_to_merge(two) -> None:
    a_run(two, trips(two), "done", *DONE, text=SUITE)
    same(page(two), "READY TO ADD" + HEAD + "Everything is done. It only has to be added.\n" + ALL_ADDED + FOLLOWS + LEAVES + """
[Add Saved trips to your project]
▸ More detail
[Ask for changes] Less than a minute and $0.00
""")


def main_moved(w) -> None:
    (w.alpha_repo / "src/a.py").write_text("A = 'mine'\n")
    git(w.alpha_repo, "commit", "-qam", "mine")


def test_a_finished_plan_that_conflicts_with_main(two) -> None:
    a_run(two, trips(two), "done", *DONE, text=SUITE)
    main_moved(two)
    same(page(two), "CLASHES WITH YOUR PROJECT" + HEAD + "Everything is done. But your project changed in the same places since, so it can't be added yet.\n"
         + ALL_ADDED + FOLLOWS + LEAVES + """
[Bring up to date]
▸ More detail
[Ask for changes] Less than a minute and $0.00
""")


def test_a_plan_he_sent_back(two) -> None:
    failed(two)
    planning.change(plain(two), "saved-trips-v1", "Fewer parts.")
    same(page(two).split("\n\n")[0], "GOING BACK TO CLAUDE" + HEAD + "Claude hasn't picked it up yet. It will when you next talk to it.")


def test_a_plan_thats_merged(two) -> None:
    run = a_run(two, trips(two), "done", *DONE, text=SUITE)
    planruns.close(run.id, "abc1234")
    day = dt.date.today()
    same(page(two), "IN YOUR PROJECT" + HEAD + f"It's in your project since {day:%B} {day.day}.\n" + ALL_ADDED + FOLLOWS + LEAVES + """
▸ More detail
Less than a minute and $0.00
""")


OLD = """
WAITING FOR YOUR APPROVAL
TripStore in the code
Trips are kept by TripStore once another part is done.
(Written from the task list)

What it adds, and who does it
  First
    Backend: Add the code, like storage engine
  Last
    Tests: Another part starting point is green in a separate copy

One choice for you
  The plan already decides this. Is it right?
  ○ Two stop ids, see storage engine
      You get: It's what the plan is built on.
      You give up: Not written down. Ask about it below
      Extra work: None

▸ More detail
[Approve and start] [Ask for changes] Up to $1.00
"""


def test_a_plan_from_before_says_who_wrote_its_words(two) -> None:
    """Break 4 target, for a plan: its text is made from the task list, and the page says so."""
    fm = {"title": "TripStore in `src/a.py`", "spec": "[[spec]]", "summary": "Trips are kept by `TripStore` once t1 is done.", "tasks": [
              task("t1", summary="add TripStore.add() in src/a.py, like [[storage-engine]]"),
              task("t2", agent="tests", summary="the t1 baseline is green in a worktree")],
          "decisions": [{"category": "schema", "choice": "two stop ids, see [[storage-engine]]", "basis": "new"}]}
    plans.submit(plain(two), "claude", "old", fm, "Why.", daily_cap=2.0)
    same(plan_text(planpage.detail(plain(two), "old-v1")), OLD)


# A decision, of each kind ----------------------------------------------------------------------------------------------------

def asked(w, run) -> messages.Message:
    return items.hand_over(open_question(w, "What happens when a rider saves the same trip twice in TripStore.add()?", plan_run=run.id, task="t2"))


SAID = {"title": "Saving a trip twice", "headline": "What happens when a rider saves the same trip twice?",
        "why": "Neither the plan nor anything you decided says, and the first screen's list depends on it.",
        "options": [{"name": "Keep one", "good": "The list stays short.", "but": "Riders may wonder where the second went.",
                     "work": [{"files": ["src/c.py"], "budget_usd": 0.05}]},
                    {"name": "Say it's saved already", "good": "Nobody is surprised.", "but": "One more message to read.", "work": []}],
        "suggested": {"option": 2, "why": "The plan says riders see every trip they saved.", "basis": "plan:t2"}}


@pytest.fixture
def question(two):  # noqa: F811
    with running(two) as run:
        yield two, run, asked(two, run)


def test_your_call(question) -> None:
    w, _, q = question
    srv, _ = several(w, {})
    tool(srv, "escalate", questions=[q.id], **SAID)
    same(item(w), """
YOUR CALL
What happens when a rider saves the same trip twice?
Neither the plan nor anything you decided says, and the first screen's list depends on it.
○ Say it's saved already   (I'd pick this)
    The plan says riders see every trip they saved.  [Open it]
    You get: Nobody is surprised.
    You give up: One more message to read.
    Extra work: None
○ Keep one
    You get: The list stays short.
    You give up: Riders may wonder where the second went.
    Extra work: Small. It fits what this plan may still cost
[Ask Claude]
▭ Ask about this, or say what you want instead
Backend waits for your answer. The others keep working.
""")
    # ★ What was asked and what it holds up aren't on the card; they're kept, for the orchestrator and the activity history.
    assert waiting.listed(plain(w))[0]["facts"] == ["Backend (t2) asks: What happens when a rider saves the same trip twice in TripStore.add()?",
                                                    "Held up until you answer: t2, t4"]


def test_your_call_before_the_orchestrator_wrote_anything(question) -> None:
    """Break 4 target, for a decision."""
    same(item(question[0]), """
YOUR CALL
What happens when a rider saves the same trip twice in the code?
Backend can't go on without an answer, and no other agent gave one.
(Written from the records)
[Ask Claude]
▭ Ask about this, or say what you want instead
Backend waits for your answer. The others keep working.
""")


def test_your_call_when_an_agent_checks_in(question) -> None:
    w, run, q = question
    items.settle(q.item)
    items.add("alpha", items.CHECKIN, "c1", run.id, "t2")
    prompt = SimpleNamespace(id="c1", panel="checkin", heading="Backend has stopped to check in with you. How should it go on?",
                             facts=["Why now: half of its budget is spent", "Try 2 of 4", "This run: $0.05 of $0.10"], choices=("c", "r", "s"))
    same(item(w, {"c1": prompt}), """
YOUR CALL
Backend has stopped to check in with you. How should it go on?
Half of its budget is spent. Try 2 of 4.
(Written from the records)
[c] [r] [s]
Backend waits for your answer. The others keep working.
""")


def test_something_went_wrong(two) -> None:
    failed(two)
    same(item(two), """
SOMETHING IS STUCK
Saved trips couldn't be finished
Backend tried twice and stopped. It was working on: A list of saved trips on the first screen. 2 of 4 parts are done.
(Written from the records)
[Have Claude change the plan] [Leave it as it is]
▭ Ask about this, or say what you want instead
""")
    srv, _ = several(two, {})
    tool(srv, "summarize", item=waiting.listed(plain(two))[0]["id"], headline="The list of saved trips keeps losing the newest one",
         why="Backend tried twice. The first screen reads the list before the new trip is stored.",
         options=[{"name": "Store the trip before the list is read", "good": "The list is always right.", "but": "Saving takes a moment longer."}])
    same(item(two), """
SOMETHING IS STUCK
The list of saved trips keeps losing the newest one
Backend tried twice. The first screen reads the list before the new trip is stored.
○ Store the trip before the list is read
    You get: The list is always right.
    You give up: Saving takes a moment longer.
    Extra work: Big. It needs a new plan
[Have Claude change the plan] [Leave it as it is]
▭ Ask about this, or say what you want instead
""")


def test_ready_to_add(two) -> None:
    a_run(two, trips(two), "done", *DONE, text=SUITE)
    (n,) = versioncontrol.needs(plain(two))
    same(need_text(n), """
Saved trips
Saved trips is finished and ready to add. Shall I add it?
  ✓ All 214 tests pass, with everything the plan added
  ✓ Every test that passed before still passes
[Add it] [Let me try it first] [Set it aside]
""")


def test_finished_but_it_cant_be_added_yet(two) -> None:
    a_run(two, trips(two), "done", *DONE, text=SUITE)
    main_moved(two)
    (n,) = versioncontrol.needs(plain(two))
    same(need_text(n), """
Saved trips
Saved trips is finished, but I didn't add it: it changes the same places as something else.
  ✓ All 214 tests pass, with everything the plan added
  ✓ Every test that passed before still passes
[Let me try it first] [Have them settle it] [Have it changed] [Set it aside]
""")


def test_worth_keeping(two) -> None:
    lesson = tools.propose_lesson(plain(two), "inbox/a.md", LESSON_NOTE.format(title="Write the test first"), "deepseek", "a lesson")
    items.add("alpha", items.PRACTICE, lesson.id)
    same(item(two), """
WORTH REMEMBERING?
Write the test first
An agent learned this while it worked, and thinks it holds for other projects too.
  ✓ If you keep it, every agent in every project gets it
  ✓ You can take it back at any time
[Keep it] [Not this one]
▸ More detail: Where it came from, What would be saved
""")
