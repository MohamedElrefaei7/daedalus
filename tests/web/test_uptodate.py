"""Commit 22c: a finished plan that conflicts with main is settled inside Daedalus, and still merged only by Mohamed."""

from __future__ import annotations

from pathlib import Path

import pytest
from core_conftest import git, git_commit_all, write_raw
from parallel import Truth, writes
from test_loop import plain, proj, turn  # noqa: F401  (proj is a fixture)
from test_parallel import two  # noqa: F401  (a fixture)
from test_plan_actions import finished, head
from test_several import several
from web_helpers import action, client, tab

from daedalus.app import acts, describe, planpage, waiting
from daedalus.core import goals, items, planruns, worktree
from daedalus.terminal import closing, uptodate
from daedalus.terminal import loop as goal_loop

MINE = 'def test_mine():\n    assert src("a").M == 5\n'
PLANS = 'def test_one():\n    assert src("a").A == 2\n'


@pytest.fixture
def clash(two):  # noqa: F811
    """★ The plan makes A 2 and main adds M, on neighbouring lines, and each side wrote a test in the same new file."""
    from core_conftest import write_note

    for n in ("a", "b"):
        (two.alpha_repo / f"tests/test_{n}.py").unlink()
    write_note(two.alpha, "concepts/spec.md", "concept", "# Spec\n\nWhat we want.\n", related=["[[storage-engine]]"])
    git_commit_all(two.alpha_repo)
    run = finished(two, "one", "a")
    write_raw(two.alpha_repo, "src/a.py", "A = 0\nM = 5\n")
    write_raw(two.alpha_repo, "tests/test_one.py", MINE)
    git_commit_all(two.alpha_repo)
    assert closing.fits_main(plain(two), run)[0] == ("src/a.py", "tests/test_one.py")
    return two, run


BOTH = writes(a="A = 2\nM = 5", test_one=f"{PLANS}\n\n{MINE}".rstrip())


def bring(w, *tries, runner=None, then=lambda ws: None):
    """His click, as the page sends it. Returns what came back, the server and the model."""
    srv, fake = several(w, {"update": [r for calls in tries for r in turn(*calls)]}, runner)
    (item,) = [i for i in waiting.listed(plain(w)) if i["kind"] == items.MERGE]
    assert [o["name"] for o in item["options"]] == ["Bring it up to date", "Have Claude change the plan"]
    with client(srv) as c, tab(c) as (ws, _):
        done = action(ws, item["options"][0]["do"], item["options"][0]["args"])
        then(ws)
    return done, srv, fake


def last(run) -> dict:
    return uptodate.states(run)[-1]


def missed(run, n=-1) -> set[str]:
    return {g["name"] for g in last(run)["iterations"][n]["guards"] if not g["held"]}


def test_a_conflict_is_settled_in_a_copy_and_waits_for_his_merge(clash) -> None:
    """Break 4 target, and the whole way: main never moves until he presses Merge, and the suite runs again when he does."""
    w, run = clash
    main, plans_own = head(w.alpha_repo), worktree.head_of(w.alpha_repo, run.branch)
    runs = []

    def then(ws) -> None:
        assert not worktree.code_commits(w.alpha_repo, main, head(w.alpha_repo)), "it reached main without his press"
        (item,) = [i for i in waiting.listed(plain(w)) if i["kind"] == items.MERGE]
        assert [b["label"] for b in item["buttons"]] == ["Merge one"]
        facts = "\n".join(item["facts"])
        assert item["facts"][0].startswith("Backend brought it up to date with main in 1 try")
        for part in ("src/a.py, what main changed:\n@@", "+M = 5", "src/a.py, what the plan changed:\n@@", "+A = 2",
                     "tests/test_one.py, both together now:\n@@"):
            assert part in facts, part
        srv_calls = srv_runner.calls
        n = len(srv_calls)
        assert action(ws, "wt_merge", item["buttons"][0]["args"], aid="m")["ok"]
        runs.extend(argv for argv, _ in srv_calls[n:])

    srv_runner = Truth()
    done, _, fake = bring(w, BOTH, runner=srv_runner, then=then)
    assert done["ok"] and "What main changed" in fake.said_to("update") and "<<<<<<<" not in fake.said_to("update").split("## src/a.py")[0]
    assert list(goals.SUITE_ARGV) in runs, "what an agent settled was merged without the suite running again"
    assert git(w.alpha_repo, "show", "HEAD:src/a.py") == "A = 2\nM = 5\n" and planruns.get(run.id).closed
    assert not worktree.records("alpha"), "its copy was left"
    log = git(w.alpha_repo, "log", "-p", "--first-parent", "-m", f"{main}..HEAD")
    assert "<<<<<<<" not in log and git(w.alpha_repo, "merge-base", "--is-ancestor", plans_own, "HEAD") == ""
    assert not git(w.alpha_repo, "log", "--format=%H", "-S<<<<<<< ", f"{main}..HEAD").strip(), "the markers are in main's history"


@pytest.mark.parametrize("wrote, guard, says", [
    (writes(a="A = 2\nM = 5", test_one=PLANS.rstrip()), "both_sides", "main's tests/test_one.py::test_mine"),
    (writes(a="A = 2\nM = 5", test_one=MINE.rstrip()), "both_sides", "the plan's tests/test_one.py::test_one"),
    (writes(a="A = 2\nM = 5", test_one=f"{PLANS}\n\ndef test_mine():\n    src('a')"), "tests_kept", "test_mine checks less"),
    (writes(a="A = 2", test_one=f"{PLANS}\n\n{MINE}".rstrip()), "still_passing", "tests/test_one.py::test_mine"),
], ids=["main's test", "the plan's test", "a check", "main's code"])
def test_dropping_one_side_is_never_done(clash, wrote, guard, says) -> None:
    """Break 1 target."""
    w, run = clash
    before = worktree.head_of(w.alpha_repo, run.branch)
    bring(w, wrote, wrote)
    state = last(run)
    assert not state["done"] and guard in missed(run), "one side's work was dropped, and it counts as settled"
    assert says in "; ".join(g["detail"] for g in state["iterations"][-1]["guards"])
    assert worktree.head_of(w.alpha_repo, run.branch) == before and len(state["iterations"]) == 2


def test_a_marker_that_is_left_is_never_done(clash) -> None:
    """Break 2 target. In a string, where Python doesn't mind it."""
    w, run = clash
    left = writes(a='A = 2\nM = 5\nNOTE = """\n<<<<<<< HEAD\n"""', test_one=f"{PLANS}\n\n{MINE}".rstrip())
    bring(w, left, BOTH)
    assert not last(run)["iterations"][0]["done"], "a conflict marker was left, and it counts as settled"
    assert missed(run, 0) == {"no_markers"} and "src/a.py:4" in last(run)["iterations"][0]["guards"][0]["detail"]
    assert last(run)["landed"], "and the next try put it right"


def test_it_changes_nothing_but_the_files_that_conflict(clash) -> None:
    """Break 3 target: the tool refuses it, and the check would find it."""
    w, run = clash

    class Leaks(Truth):
        """A run that writes: the sandbox forbids it, so this stands for whatever else could."""

        def __call__(self, session, argv, wt, **kw):
            if "--update" in str(wt):
                (Path(wt) / "src/b.py").write_text("B = 9\n")
            return super().__call__(session, argv, wt, **kw)

    _, _, fake = bring(w, (*writes(b="B = 9"), *BOTH), BOTH, runner=Leaks())
    assert "Refused by rule 6" in str(fake.bodies()[1]["messages"]), "the agent could write another file"
    assert "only_its_files" in missed(run) and not last(run)["done"], "another file changed, and it counts as settled"
    assert "src/b.py" in planpage.detail(plain(w), "one-v1")["actions"]["note"]


def test_after_two_tries_he_gets_the_reason_and_claude_or_discard(clash) -> None:
    w, run = clash
    done, srv, _ = bring(w, (), ())
    state = last(run)
    assert (state["limit_iterations"], state["limit_budget"], len(state["iterations"])) == (2, 0.05, 2)
    (item,) = [i for i in waiting.listed(plain(w)) if i["kind"] == items.MERGE]
    assert not item["buttons"] and "conflict markers are left at src/a.py:1" in "".join(item["facts"]) and describe.REVISE_HINT in item["facts"]
    page = planpage.detail(plain(w), "one-v1")
    assert page["status"] == "conflict" and "update" not in page["actions"] and page["actions"]["discard"]["type"] == "one-v1"
    assert planruns.get(run.id).status == "done", "nothing about the plan itself failed"
    assert goal_loop.resumable("alpha") == [], "/goal resume would go on with it"
    with client(srv) as c, tab(c) as (ws, _):
        refused = action(ws, "update", {"plan": "one-v1"})
        assert not refused["ok"] and "Nothing was started" in refused["html"]
    write_raw(w.alpha_repo, "src/a.py", "A = 0\nM = 6\n")
    write_raw(w.alpha_repo, "tests/test_one.py", MINE.replace("5", "6"))
    git_commit_all(w.alpha_repo)
    assert "update" in planpage.detail(plain(w), "one-v1")["actions"], "main moved, so it's worth another go"
    closing.discard(plain(w), run, force=True)
    assert not worktree.records("alpha"), "discarding the plan left the try's copy"


def test_stopped_partway_it_goes_on_and_a_test_removed_on_purpose_isnt_asked_for(clash) -> None:
    w, run = clash
    srv, fake = several(w, {"update": [lambda: srv.ui.cancelled.set() or turn()[-1], *turn(*BOTH)]})
    with client(srv) as c, tab(c) as (ws, _):
        action(ws, "update", {"plan": "one-v1"})
        assert last(run)["status"] == "paused"
        assert planpage.detail(plain(w), "one-v1")["actions"]["update"]["note"] == describe.UPDATE_STOPPED
        assert action(ws, "update", {"plan": "one-v1"}, aid="again")["ok"]
    assert last(run)["landed"] and len(uptodate.states(run)) == 1
    had = {"x": 'def test_x():\n    assert x\n', "none": ""}
    assert uptodate.dropped_checks("t.py", had["x"], [had["none"], had["x"]], "") == []
    assert uptodate.dropped_checks("t.py", "", [had["none"], had["x"]], "") == ["t.py::test_x checks less than it did"]


def test_a_card_can_ask_for_it_and_only_his_click_starts_it(clash) -> None:
    w, _run = clash
    srv, _ = several(w, {})
    act = acts.ACTS["bring_up_to_date"]
    assert act.tier == "card" and "Backend settles the conflict in src/a.py, tests/test_one.py" in act.describe({"plan": "one-v1"}, srv.app)
    assert not uptodate.states(_run)
