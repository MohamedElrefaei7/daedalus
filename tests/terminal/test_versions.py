"""Commit 25.0: what can be done to the project itself. Nothing is ever lost, nothing is rewritten, and nothing is said that isn't so."""

from __future__ import annotations

import multiprocessing
import os
from pathlib import Path

import pytest
from conftest import git, head
from test_loop import plain
from versions_help import code, commit, finished, key, on_disk, proj, spy_git, suite, w, write  # noqa: F401  (three are fixtures)

from daedalus.app import describe
from daedalus.core import history, items, messages, planruns, queue, versions, worktree
from daedalus.terminal import closing, followed, versions as acts
from daedalus.terminal.versions import Refused, VersionError

pytestmark = pytest.mark.as_shipped
FARES = {"src/fares.py": "PRICE = 1\n", "tests/test_fares.py": "# needs src/fares.py: PRICE = 1\n"}
MAPS = {"src/maps.py": "MAP = 1\n", "tests/test_maps.py": "# needs src/maps.py: MAP = 1\n"}


def state(w, k: str) -> str:
    return acts.find(plain(w), k).state


# Adding, taking out, and adding again --------------------------------------------------------------------------------------------

def test_added_taken_out_and_really_back(w, suite) -> None:
    """Break 2 target: git calls its branch merged already, so merging it again brings nothing."""
    s, run = plain(w), finished(w, "fares", FARES)
    before = code(w)
    a = acts.add(s, key(run), runner=suite)
    assert (a.status, a.detail["checked"], a.who, state(w, key(run))) == ("done", True, "asked", "in")
    assert code(w) == on_disk(w) == {**before, **FARES} and planruns.get(run.id).merged_sha == a.target
    out = acts.take_out(s, [key(run)], runner=suite)
    assert code(w) == on_disk(w) == before and state(w, key(run)) == "out"
    again = acts.add(s, key(run), runner=suite)
    assert code(w) == on_disk(w) == {**before, **FARES}, "it says it's back, and its files aren't there"
    assert state(w, key(run)) == "in"
    acts.take_out(s, [key(run)], runner=suite)
    assert code(w) == before and state(w, key(run)) == "out"
    assert len({a.id, out.id, again.id}) == 3


def test_what_was_done_to_it_since_comes_back_too(w, suite) -> None:
    s, run = plain(w), finished(w, "fares", FARES)
    acts.add(s, key(run), runner=suite)
    acts.take_out(s, [key(run)], runner=suite)
    rec = worktree.get("alpha", run.wt_slug)
    write(Path(rec.path), {"src/fares.py": "PRICE = 1\nMORE = 2\n"})
    git(Path(rec.path), "commit", "-qam", "newer")
    acts.add(s, key(run), runner=suite)
    assert code(w)["src/fares.py"] == "PRICE = 1\nMORE = 2\n"
    acts.take_out(s, [key(run)], runner=suite)
    assert not set(FARES) & set(code(w)), "part of it stayed behind"


def test_a_part_that_didnt_come_back_is_never_called_back(w, suite, monkeypatch) -> None:
    s, run = plain(w), finished(w, "fares", FARES)
    acts.add(s, key(run), runner=suite)
    acts.take_out(s, [key(run)], runner=suite)
    before = head(w.alpha_repo)
    monkeypatch.setattr(history, "undone", lambda repo, main, commits, subject: history.added(repo, main, acts.find(s, key(run)).tip, "merge"))
    with pytest.raises(VersionError, match="part of it was missing"):
        acts.add(s, key(run), runner=suite)
    assert head(w.alpha_repo) == before


def test_what_later_work_needs_stays_and_he_is_told_what_else_would_go(w, suite) -> None:
    """Break 3 target."""
    s, fares = plain(w), finished(w, "fares", FARES)
    acts.add(s, key(fares), runner=suite)
    tickets = finished(w, "tickets", {"src/tickets.py": "import fares\n", "tests/test_tickets.py": "# needs src/fares.py: PRICE\n"})
    acts.add(s, key(tickets), runner=suite)
    maps = finished(w, "maps", MAPS)
    acts.add(s, key(maps), runner=suite)
    at, files = head(w.alpha_repo), on_disk(w)
    with pytest.raises(VersionError) as e:
        acts.take_out(s, [key(fares)], runner=suite)
    assert head(w.alpha_repo) == at and on_disk(w) == files, "the project was changed though something still needs it"
    assert e.value.needs == (key(tickets),) and str(e.value) == "tickets plan needs fares plan, so it would have to come out too. Nothing changed."
    acts.take_out(s, [key(fares), key(tickets)], runner=suite)
    assert {"src/fares.py", "src/tickets.py"}.isdisjoint(code(w)) and "src/maps.py" in code(w)
    assert (state(w, key(fares)), state(w, key(tickets)), state(w, key(maps))) == ("out", "out", "in")
    acts.add(s, key(fares), runner=suite)
    assert "src/fares.py" in code(w) and "src/tickets.py" not in code(w), "only the one he asked for comes back"


def test_the_same_places_changed_since_is_told_too(w, suite) -> None:
    s, one = plain(w), finished(w, "fares", FARES)
    acts.add(s, key(one), runner=suite)
    two = finished(w, "discounts", {"src/fares.py": "PRICE = 1 - 0.5\n"})
    acts.add(s, key(two), runner=suite)
    at = head(w.alpha_repo)
    with pytest.raises(VersionError, match="^discounts plan needs fares plan"):
        acts.take_out(s, [key(one)], runner=suite)
    assert head(w.alpha_repo) == at


def test_one_that_clashes_or_breaks_something_changes_nothing(w, suite) -> None:
    s, one, two = plain(w), finished(w, "fares", FARES), finished(w, "free", {"src/fares.py": "PRICE = 0\n"})
    acts.add(s, key(one), runner=suite)
    three = finished(w, "breaks", {"src/other.py": "1\n", "tests/test_other.py": "# needs src/fares.py: PRICE = 5\n"})
    at = head(w.alpha_repo)
    with pytest.raises(VersionError) as e:
        acts.add(s, key(two), runner=suite)
    assert str(e.value) == describe.VERSION_CLASH and e.value.files == ("src/fares.py",)
    with pytest.raises(VersionError) as e:
        acts.add(s, key(three), runner=suite)
    assert str(e.value) == describe.VERSION_CHECK_FAILED and "tests/test_other.py" in e.value.detail
    assert head(w.alpha_repo) == at and not worktree._dirty(w.alpha_repo)


def test_going_back_is_a_new_step_and_can_be_undone(w, suite) -> None:
    s = plain(w)
    start, old = head(w.alpha_repo), code(w)
    one, two = finished(w, "fares", FARES), finished(w, "maps", MAPS)
    acts.add(s, key(one), runner=suite)
    acts.add(s, key(two), runner=suite)
    full, notes = code(w), git(w.alpha_repo, "rev-parse", "HEAD:vault")
    at = head(w.alpha_repo)
    a = acts.go_back(s, start, "December 18")
    assert code(w) == on_disk(w) == old and git(w.alpha_repo, "rev-parse", "HEAD:vault") == notes, "the notes went back with it"
    assert worktree.contains(w.alpha_repo, head(w.alpha_repo), at), "history was rewritten"
    assert state(w, key(one)) == state(w, key(two)) == "out"
    acts.add(s, key(two), runner=suite)
    assert "src/maps.py" in code(w) and "src/fares.py" not in code(w)
    acts.take_out(s, [key(two)], runner=suite)
    acts.undo(s, a.id, runner=suite)
    assert code(w) == full and state(w, key(one)) == state(w, key(two)) == "in"
    acts.take_out(s, [key(one)], runner=suite)
    assert "src/maps.py" in code(w) and "src/fares.py" not in code(w)


def test_undo_does_exactly_that_once(w, suite) -> None:
    s, one, two = plain(w), finished(w, "fares", FARES), finished(w, "maps", MAPS)
    acts.add(s, key(one), runner=suite)
    a = acts.add(s, key(two), runner=suite)
    out = acts.undo(s, a.id, runner=suite)
    with pytest.raises(VersionError, match="undone already"):
        acts.undo(s, a.id, runner=suite)
    assert (state(w, key(one)), state(w, key(two))) == ("in", "out")
    acts.undo(s, out.id, runner=suite)
    assert state(w, key(two)) == "in"
    aside = acts.set_aside(s, key(finished(w, "later", {"src/l.py": "1\n"})))
    acts.undo(s, aside.id)
    assert not versions.aside("alpha")


# History -----------------------------------------------------------------------------------------------------------------------------

BANNED = {"reset", "rebase", "filter-branch", "update-ref", "push", "stash", "clean"}


def test_nothing_ever_rewrites_the_projects_history(w, suite, monkeypatch, tmp_path) -> None:
    """★ Break 1 target: what git was really told, by every action, and not what the source says."""
    s, calls = plain(w), spy_git(monkeypatch)
    start = head(w.alpha_repo)
    one, two = finished(w, "fares", FARES), finished(w, "maps", MAPS)
    calls.clear()
    line = [start]

    def did(a):
        line.append(head(w.alpha_repo))
        return a
    did(acts.add(s, key(one), runner=suite))
    did(acts.take_out(s, [key(one)], runner=suite))
    did(acts.add(s, key(one), runner=suite))
    acts.set_aside(s, key(two))
    acts.pick_up(s, key(two))
    did(acts.add(s, key(two), runner=suite))
    back = did(acts.go_back(s, start, "the start"))
    did(acts.undo(s, back.id, runner=suite))
    copy = acts.separate_copy(s, "Dark colours")
    write(Path(copy.detail["path"]), {"src/dark.py": "D = 1\n"})
    did(acts.add(s, "copy:copy-dark-colours", runner=suite))
    write(w.alpha_repo, {"src/dark.py": "D = 2\n"})
    acts.keep_edits(s, ["src/dark.py"], "My edits")
    acts.tidy_up(s, [x.key for x in acts.finished_copies(s)])
    acts.recover(s)
    mine = os.path.realpath(w.alpha_repo)
    verbs = [next(a for a in argv[argv.index("-C") + 2:] if not a.startswith("-") and "=" not in a) for where, argv in calls if where == mine]
    assert not BANNED & set(verbs), f"git was told to {BANNED & set(verbs)}"
    moved = [argv for (where, argv), v in zip([c for c in calls if c[0] == mine], verbs) if v in ("merge", "commit", "checkout", "switch", "pull", "am", "cherry-pick", "revert")]
    assert moved and all("--ff-only" in argv for argv in moved), "main was moved by something that isn't a step forward"
    assert not [argv for _, argv in calls if {"--force", "-f", "--amend", "--force-with-lease"} & set(argv) and not {"worktree", "add"} & set(argv)]
    for a, b in zip(line, line[1:]):
        assert a != b and worktree.contains(w.alpha_repo, b, a), "a commit of main isn't in its history any more"


# His own edits --------------------------------------------------------------------------------------------------------------------------

def actions_of(s, w, suite):
    """Every action that moves the project: (its name, what gets it ready, what it changes)."""
    return {
        "add": lambda: acts.add(s, key(planruns.runs("alpha")[0]), runner=suite),
        "take out": lambda: acts.take_out(s, [key(planruns.runs("alpha")[0])], runner=suite),
        "add again": lambda: acts.add(s, key(planruns.runs("alpha")[0]), runner=suite),
        "go back": lambda: acts.go_back(s, git(w.alpha_repo, "rev-parse", "HEAD~1").strip(), "then"),
    }


@pytest.mark.parametrize("what", ["add", "take out", "add again", "go back"])
def test_his_unsaved_edits_are_never_lost_or_included(w, suite, what) -> None:
    """★ Break 4 target. One in a file it changes stops it; one anywhere else stays exactly as it was, and isn't part of it."""
    s = plain(w)
    commit(w, {"src/fares.py": "OLD = 1\n", "notes.txt": "a\n"})
    finished(w, "fares", FARES)
    do = actions_of(s, w, suite)
    for name in ("add", "take out", "add again"):
        if name == what:
            break
        do[name]()
    at = head(w.alpha_repo)
    write(w.alpha_repo, {"src/fares.py": "his = 1\n"})
    with pytest.raises(VersionError) as e:
        do[what]()
    assert e.value.why == "edits" and "src/fares.py" in str(e.value) and "I didn't touch them" in str(e.value)
    assert (w.alpha_repo / "src/fares.py").read_text() == "his = 1\n" and head(w.alpha_repo) == at, "his edit was lost"
    git(w.alpha_repo, "restore", "src/fares.py")
    write(w.alpha_repo, {"notes.txt": "b\n", "src/new.txt": "mine\n"})
    git(w.alpha_repo, "add", "notes.txt")
    do[what]()
    assert head(w.alpha_repo) != at and (w.alpha_repo / "notes.txt").read_text() == "b\n" and (w.alpha_repo / "src/new.txt").read_text() == "mine\n"
    assert code(w)["notes.txt"] == "a\n" and "src/new.txt" not in code(w), "his edit was included"
    assert sorted(git(w.alpha_repo, "status", "--porcelain").splitlines()) == ["?? src/new.txt", "M  notes.txt"]


def test_a_file_git_ignores_is_his_too(w, suite) -> None:
    commit(w, {".gitignore": "local.txt\n"})
    run = finished(w, "fares", {"src/f.py": "1\n"})
    rec = worktree.get("alpha", run.wt_slug)
    write(Path(rec.path), {"local.txt": "theirs\n"})
    git(Path(rec.path), "add", "-f", "local.txt")
    git(Path(rec.path), "commit", "-qm", "it")
    write(w.alpha_repo, {"local.txt": "his\n"})
    with pytest.raises(VersionError, match="local.txt"):
        acts.add(plain(w), key(run), runner=suite)
    assert (w.alpha_repo / "local.txt").read_text() == "his\n"


def test_his_edits_are_kept_in_a_copy_only_when_he_says_so(w, suite) -> None:
    s = plain(w)
    commit(w, {"src/a.py": "A = 1\n"})
    write(w.alpha_repo, {"src/a.py": "A = 2\n", "src/b.py": "B = 1\n"})
    given = acts.edits_seen(s, ["src/a.py", "src/b.py"])
    write(w.alpha_repo, {"src/a.py": "A = 3\n"})
    with pytest.raises(VersionError, match="changed since"):
        acts.keep_edits(s, ["src/a.py", "src/b.py"], "My edits", given)
    assert (w.alpha_repo / "src/a.py").read_text() == "A = 3\n"
    a = acts.keep_edits(s, ["src/a.py", "src/b.py"], "My edits")
    assert (Path(a.detail["path"]) / "src/a.py").read_text() == "A = 3\n" and (Path(a.detail["path"]) / "src/b.py").read_text() == "B = 1\n"
    assert not worktree._dirty(w.alpha_repo) and (w.alpha_repo / "src/a.py").read_text() == "A = 1\n"
    acts.add(s, a.keys[0], runner=suite)
    assert code(w)["src/a.py"] == "A = 3\n"


# What he was shown ---------------------------------------------------------------------------------------------------------------------------

def test_a_yes_from_before_the_project_moved_does_nothing(w, suite) -> None:
    """Break 5 target. A note saved meanwhile isn't the project moving; what goes back or away is tied to every commit."""
    s, run = plain(w), finished(w, "fares", FARES)
    given = acts.seen(s, key(run))
    (w.alpha / "inbox").mkdir(exist_ok=True)
    commit(w, {"vault/inbox/a.md": "a note\n"})
    assert acts.seen(s, key(run)) == given
    commit(w, {"src/his.py": "1\n"})
    at = head(w.alpha_repo)
    with pytest.raises(VersionError, match="changed since you were shown this"):
        acts.add(s, key(run), runner=suite, given=given)
    assert head(w.alpha_repo) == at, "it was added on a yes from before the project moved"
    exact = acts.seen(s, exact=True)
    commit(w, {"vault/inbox/a.md": "another\n"})
    with pytest.raises(VersionError, match="changed since"):
        acts.go_back(s, at, "then", given=exact)


def test_main_moving_while_its_checked(w, suite) -> None:
    """Notes saved during the tests don't stop it: the code that lands is the code that was tested. Code saved then does."""
    s, run = plain(w), finished(w, "fares", FARES)
    (w.alpha / "inbox").mkdir(exist_ok=True)
    suite.before = lambda wt: commit(w, {f"vault/inbox/{len(suite.ran)}.md": "x\n"})
    acts.add(s, key(run), runner=suite)
    assert state(w, key(run)) == "in" and "vault/inbox/1.md" in git(w.alpha_repo, "ls-tree", "-r", "--name-only", "HEAD")
    two = finished(w, "maps", MAPS)
    suite.before = lambda wt: commit(w, {"src/his.py": "1\n"})
    at = head(w.alpha_repo)
    with pytest.raises(VersionError, match="changed since"):
        acts.add(s, key(two), runner=suite)
    assert head(w.alpha_repo) == git(w.alpha_repo, "rev-parse", "HEAD").strip() and git(w.alpha_repo, "rev-parse", "HEAD^").strip() == at
    assert "src/maps.py" not in code(w)


# Finished work goes in, and he's told ------------------------------------------------------------------------------------------------------------

def verdicts(monkeypatch, *said: str) -> None:
    rows = [{"key": str(n), "text": f"your choice {n}", "ref": "", "verdict": v, "why": "", "lines": [], "tasks": ["t1"]} for n, v in enumerate(said, 1)]
    monkeypatch.setattr(followed, "of_plan", lambda session, run: {"rows": rows, "left": [], "why": "", "later": []})


def test_finished_work_is_added_by_his_setting_and_the_record_says_so(w, suite, monkeypatch) -> None:
    run = finished(w, "fares", FARES)
    verdicts(monkeypatch, "followed", "can't tell")
    (a,) = acts.add_finished(plain(w), suite)
    assert (a.kind, a.who, a.status, a.detail["checked"]) == ("add", "standing", "done", True) and "src/fares.py" in code(w)
    assert a.detail["unsure"] == ["your choice 2"], "nobody could tell, and the message doesn't say so"
    assert len(suite.ran) == 1 and acts.add_finished(plain(w), suite) == [] and state(w, key(run)) == "in"


def ask_open(w, run, monkeypatch) -> None:
    place = messages.Place("alpha", "backend", "r1", 0, plan_run=run.id, task="t1", origin="[[plans/fares-v1]]")
    m = messages.ask(plain(w), place, "orchestrator", "Which price?")
    items.hand_over(m)


SPOILT = {
    "a failed test": lambda w, run, mp: commit(w, {"tests/test_old.py": "# needs src/fares.py: PRICE = 9\n", "src/fares2.py": ""}),
    "a file outside the plan": lambda w, run, mp: None,
    "a clash": lambda w, run, mp: commit(w, {"src/fares.py": "PRICE = 7\n"}),
    "an open question": ask_open,
    "a decision not followed": lambda w, run, mp: verdicts(mp, "not followed"),
    "its note was edited": lambda w, run, mp: write(w.alpha, {"plans/fares-v1.md": (w.alpha / "plans/fares-v1.md").read_text().replace("status: accepted", "status: draft")}),
}
WHY = {"a failed test": "tests", "a file outside the plan": "outside", "a clash": "clash", "an open question": "question", "a decision not followed": "not_followed",
       "its note was edited": "edited"}


@pytest.mark.parametrize("what", SPOILT)
def test_work_is_never_added_by_itself_with(w, suite, monkeypatch, what) -> None:
    """★ Break 8 target, for each."""
    run = finished(w, "fares", FARES, owned=["src/fares.py"] if what == "a file outside the plan" else None)
    SPOILT[what](w, run, monkeypatch)
    at = head(w.alpha_repo)
    got = acts.add_finished(plain(w), suite)
    assert head(w.alpha_repo) == at, f"it was added by itself with {what}"
    assert [type(g) for g in got] == [Refused] and [y["why"] for y in got[0].why] == [WHY[what]]
    n = len(suite.ran)
    assert acts.add_finished(plain(w), suite) == [] and len(suite.ran) == n, "it's looked at over and over"


def test_two_that_finish_together_are_each_tested_on_what_the_other_left(w, suite) -> None:
    """Break 9 target: each passes alone, and the second doesn't with the first."""
    commit(w, {"src/rule.txt": "ok\n"})
    one = finished(w, "fares", {**FARES, "src/rule.txt": "changed\n"})
    two = finished(w, "free", {"src/free.py": "1\n", "tests/test_free.py": "# needs src/rule.txt: ok\n"})
    got = acts.add_finished(plain(w), suite)
    assert [type(g).__name__ for g in got] == ["Action", "Refused"] and state(w, key(one)) == "in"
    assert "src/free.py" not in code(w), "the second went in on a test from before the first did"
    assert len(suite.ran) == 2 and got[1].why[0]["why"] == "tests"


def test_work_from_before_this_was_here_waits_for_his_word(w, suite) -> None:
    """Break 10 target."""
    run = finished(w, "fares", FARES)
    con = queue.connect()
    con.execute("UPDATE plan_runs SET ended_at = '2026-12-01T00:00:00+00:00' WHERE id = ?", (run.id,))
    con.close()
    at = head(w.alpha_repo)
    assert acts.add_finished(plain(w), suite) == [] and head(w.alpha_repo) == at, "it was added by itself though it had been waiting for him"
    assert acts.find(plain(w), key(run)).held
    acts.add(plain(w), key(run), runner=suite)
    assert state(w, key(run)) == "in"


def test_his_switch_and_what_he_set_aside_or_took_out(w, suite) -> None:
    s, run = plain(w), finished(w, "fares", FARES)
    versions.set_setting("alpha", "finished", "ask")
    assert acts.add_finished(s, suite) == []
    versions.set_setting("alpha", "finished", "add")
    acts.set_aside(s, key(run))
    assert acts.add_finished(s, suite) == []
    acts.pick_up(s, key(run))
    assert len(acts.add_finished(s, suite)) == 1
    acts.take_out(s, [key(run)], runner=suite)
    assert acts.add_finished(s, suite) == [], "what he took out was put back by itself"


# A copy of his own ------------------------------------------------------------------------------------------------------------------------------------

def test_a_copy_of_his_own_goes_in_with_what_he_changed_in_it(w, suite) -> None:
    s = plain(w)
    a = acts.separate_copy(s, "Dark colours")
    there = Path(a.detail["path"])
    assert there.parent == acts.COPIES_ROOT / "alpha" and state(w, a.keys[0]) == "yours"
    write(there, {"src/dark.py": "D = 1\n", "vault/inbox/x.md": "a note\n"})
    done = acts.add(s, a.keys[0], runner=suite)
    assert code(w)["src/dark.py"] == "D = 1\n" and done.detail["left_out"] == ["vault/inbox/x.md"]
    assert acts.finished_copies(s) == [], "it still holds a note that's nowhere else"
    (there / "vault/inbox/x.md").unlink()
    assert [x.key for x in acts.finished_copies(s)] == [a.keys[0]]
    acts.tidy_up(s, [a.keys[0]])
    assert not there.exists() and state(w, a.keys[0]) == "in"
    acts.take_out(s, [a.keys[0]], runner=suite)
    acts.add(s, a.keys[0], runner=suite)
    assert code(w)["src/dark.py"] == "D = 1\n"


# Killed halfway ------------------------------------------------------------------------------------------------------------------------------------------

def killed(fn) -> None:
    """Run it in a process of its own that dies at once, as when Daedalus is killed: nothing is cleaned up."""
    p = multiprocessing.get_context("fork").Process(target=lambda: (fn(), os._exit(0)))
    p.start()
    p.join(60)
    assert p.exitcode == 9, f"it wasn't killed where it should have been ({p.exitcode})"


def die(*_a, **_kw):
    os._exit(9)


@pytest.mark.filterwarnings("ignore:.*fork.*:DeprecationWarning")
@pytest.mark.parametrize("where", ["before main moves", "in the middle of the files", "after main moved"])
@pytest.mark.parametrize("what", ["add", "take out", "add again", "go back"])
def test_killed_in_the_middle_its_either_before_or_after(w, suite, monkeypatch, what, where) -> None:
    """★ Break 11 target."""
    s = plain(w)
    commit(w, {"src/fares.py": "OLD = 1\n"})
    run = finished(w, "fares", FARES)
    do = actions_of(s, w, suite)
    for name in ("add", "take out", "add again"):
        if name == what:
            break
        do[name]()
    write(w.alpha_repo, {"his.txt": "mine\n"})
    before, was, n = code(w), head(w.alpha_repo), len(versions.actions("alpha"))
    real = history._git

    def half(repo, *args, **kw):
        if args[0] != "merge":
            return real(repo, *args, **kw)
        for f in list(history.files_between(repo, was, args[-1]))[:1]:  # one file is new, the next was being written, the lock is there
            data = history._content(repo, args[-1], f)
            (repo / f).write_bytes(data[:3]) if data is not None else (repo / f).unlink()
        (history.git_dir(repo) / "index.lock").write_text("")
        os._exit(9)

    with monkeypatch.context() as mp:
        if where == "before main moves":
            mp.setattr(history, "land", die)
        elif where == "after main moved":
            mp.setattr(acts, "_settled", die)
        else:
            mp.setattr(history, "_git", half)
        killed(do[what])
    (a,) = acts.recover(s)
    now = code(w)
    assert on_disk(w) == {**now, "his.txt": "mine\n"}, "the project folder is neither before nor after"
    assert git(w.alpha_repo, "status", "--porcelain") == "?? his.txt\n"
    if where == "after main moved":
        assert a.status == "done" and now != before and len(versions.actions("alpha")) == n + 1
        assert state(w, key(run)) == ("in" if what in ("add", "add again") else "out")
    else:
        assert a.status == "failed" and now == before and head(w.alpha_repo) == was
        do[what]()  # and it can be done now
        assert code(w) != before
    assert acts.recover(s) == []


@pytest.mark.filterwarnings("ignore:.*fork.*:DeprecationWarning")
def test_a_half_written_file_that_is_his_is_never_put_back(w, suite, monkeypatch) -> None:
    s, _run = plain(w), finished(w, "fares", FARES)
    with monkeypatch.context() as mp:
        mp.setattr(history, "land", die)
        killed(lambda: acts.add(s, key(planruns.runs("alpha")[0]), runner=suite))
    write(w.alpha_repo, {"src/fares.py": "his own, meanwhile\n"})
    (a,) = acts.recover(s)
    assert a.detail["left"] == ["src/fares.py"] and (w.alpha_repo / "src/fares.py").read_text() == "his own, meanwhile\n"


def test_only_one_at_a_time(w, suite) -> None:
    run = finished(w, "fares", FARES)
    with closing._one_merge(), pytest.raises(VersionError, match="being checked right now"):
        acts.add(plain(w), key(run), runner=suite)
