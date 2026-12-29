"""Commit 20b: running, merging and discarding a plan from its page. main moves only onto what was tested, and work that
isn't in main goes only when he types the plan's name."""

from __future__ import annotations

from pathlib import Path

import pytest
from core_conftest import git, git_commit_all, head
from parallel import ByTask, Several, Truth, writes
from test_loop import plain, proj, turn  # noqa: F401  (proj is a fixture)
from test_parallel import plan, two  # noqa: F401  (two is a fixture)
from test_planrun import runner_for, task
from test_several import BEARER, finish, run_it, several
from web_helpers import action, agents_when, client, idle_after_job, make_server, on_versions, spy_registry, tab, text_of, until

from daedalus.app import commands, describe, planpage, versioncontrol, waiting
from daedalus.core import goals, planruns, plans, queue, worktree
from daedalus.core.planruns import RunError
from daedalus.terminal import closing
from daedalus.terminal.versions import VersionError
from daedalus.web import server as srv_mod


def said(done: dict) -> str:
    return text_of([{"type": "notice", "html": done["html"]}])


def finished(w, slug: str, letter: str) -> planruns.PlanRun:
    """An approved plan of one task, run to the end through the real loop: it makes src/<letter>.py's number 2, with a test."""
    t = {"files": [f"src/{letter}.py", f"tests/test_{slug}.py"], "red_test": [f"tests/test_{slug}.py"],
         "done_when": f"pytest -q tests/test_{slug}.py", "after": []}
    edit = writes(**{letter: f"{letter.upper()} = 2",
                     f"test_{slug}": f'def test_{slug}():\n    assert src("{letter}").{letter.upper()} == 2'})
    fm = {"title": f"{slug} plan", "summary": f"What {slug} changes.", "spec": "[[spec]]", "decisions": [],
          "tasks": [task("t1", **t)]}
    p = plans.submit(plain(w), "claude", slug, fm, "Why.", daily_cap=1.0).proposal
    plans.approve_plan(plain(w), p.id, daily_cap=1.0)
    run = runner_for(w, ByTask({"t1": turn(*edit)}), Several(), Truth()).run(slug)
    assert run.status == "done", run
    return run


@pytest.fixture
def pair(two):  # noqa: F811
    """★ Two finished plans that each pass alone and fail together: A is 2, B is 2, and a test says they add up to 3 at most."""
    from core_conftest import write_note

    for n in ("a", "b"):
        (two.alpha_repo / f"tests/test_{n}.py").unlink()
    write_note(two.alpha, "concepts/spec.md", "concept", "# Spec\n\nWhat we want.\n", related=["[[storage-engine]]"])
    git_commit_all(two.alpha_repo)
    return two, finished(two, "one", "a"), finished(two, "other", "b")


def act_of(w, ref: str) -> dict:
    return planpage.detail(plain(w), ref)["actions"]


# Merging ----------------------------------------------------------------------------------------------------------------

def test_two_plans_that_pass_alone_and_fail_together_never_both_reach_main(pair) -> None:
    """Break 8 target."""
    w, _one, other = pair
    srv, _ = several(w, {})
    with client(srv) as c, tab(c) as (ws, _):
        assert not act_of(w, "one-v1")["merge"]["note"], "only notes were committed since, so nothing has to be tested again"
        assert action(ws, "wt_merge", {"slug": "plan-one-v1"}, aid="m1")["ok"]
        assert srv.app.runner.calls == [], "nothing had changed, so nothing was tested again"
        main = head(w.alpha_repo)
        assert act_of(w, "other-v1")["merge"]["note"] == describe.MERGE_AGAIN
        assert describe.MERGE_AGAIN in on_versions(plain(w))["facts"]
        done = action(ws, "wt_merge", {"slug": "plan-other-v1"}, aid="m2")
        page = c.get("/api/plan_page?plan=other-v1", headers=BEARER).json()
    assert head(w.alpha_repo) == main, "main has two plans that fail together"
    assert not done["ok"] and "doesn't work together" in said(done)
    assert page["status"] == "revise" and "tests/test_sum.py::test_sum" in page["problem"] and "FAILED" in page["output"]
    assert not git(w.alpha_repo, "status", "--porcelain", "--untracked-files=no").strip()
    assert planruns.get(other.id).stop_reason == "needs_revision" and [(i["kind"], i["plan"]) for i in waiting.listed(plain(w))] == [("failed", "other-v1")]
    assert not list(Path(worktree.get("alpha", other.wt_slug).path).parent.glob("merge-*")), "the temporary copy was left"


def test_a_plan_that_still_passes_merges_after_the_second_check(pair) -> None:
    w, _one, _other = pair
    (w.alpha_repo / "src/new.py").write_text("C = 1\n")
    git(w.alpha_repo, "add", "src/new.py")
    git(w.alpha_repo, "commit", "-q", "-m", "mine")
    srv, _ = several(w, {})
    with client(srv) as c, tab(c) as (ws, _):
        assert action(ws, "wt_merge", {"slug": "plan-one-v1"})["ok"]
    (argv, where), = srv.app.runner.calls
    assert tuple(argv) == goals.SUITE_ARGV and where.name.startswith("merge-") and where != w.alpha_repo
    assert git(w.alpha_repo, "show", "HEAD:src/a.py").strip() == "A = 2"


@pytest.mark.parametrize("moved", ["main", "branch"])
def test_nothing_merges_if_main_or_the_plan_moved_during_the_check(pair, moved) -> None:
    """Break 9 target."""
    w, one, _other = pair

    def commit(name: str, where) -> None:
        (Path(where) / name).write_text("X = 1\n")
        git(where, "add", name)
        git(where, "commit", "-q", "-m", name)

    commit("src/mine.py", w.alpha_repo)
    heads = []

    def meanwhile(argv, wt) -> None:
        commit("src/later.py", w.alpha_repo if moved == "main" else one.worktree_path)
        heads.append(head(w.alpha_repo))

    with pytest.raises(worktree.WorktreeError, match="The project changed since you were shown this"):
        closing.merge(plain(w), one, Truth(meanwhile))
    assert [head(w.alpha_repo)] == heads, "it merged onto a main nobody tested it with"
    run = planruns.get(one.id)
    assert (run.status, run.closed) == ("done", False), "it can be tried again"
    assert closing.merge(plain(w), run, Truth()) == head(w.alpha_repo)


def test_a_note_committed_during_the_check_doesnt_stop_the_merge(pair) -> None:
    w, one, _other = pair
    (w.alpha_repo / "src/mine.py").write_text("X = 1\n")
    git(w.alpha_repo, "add", "src/mine.py")
    git(w.alpha_repo, "commit", "-q", "-m", "mine")

    def meanwhile(argv, wt) -> None:
        (w.alpha / "logs/later.md").write_text("# Later\n")
        git(w.alpha_repo, "add", "vault/logs/later.md")
        git(w.alpha_repo, "commit", "-q", "-m", "a log")

    assert closing.merge(plain(w), one, Truth(meanwhile)) == head(w.alpha_repo)


def test_a_plan_that_conflicts_with_main_is_never_ready_and_names_the_files(pair) -> None:
    """Break 22a/2 target. Nothing about the plan failed, so its run stays done."""
    w, one, _other = pair
    assert planpage.detail(plain(w), "one-v1")["status"] == "ready"
    srv, fake = several(w, {})
    srv.check_changes()
    (w.alpha_repo / "src/a.py").write_text("A = 7\n")
    git(w.alpha_repo, "commit", "-qam", "mine")
    assert srv.check_changes() == ["runs_changed"] and srv.lint_due, "a page that's open wouldn't hear of it"
    page = planpage.detail(plain(w), "one-v1")
    assert (page["status"], page["label"]) == ("conflict", "Clashes with your project") and "src/a.py" in page["why"]
    assert "merge" not in page["actions"]
    (card,) = [c for c in planpage.cards(plain(w))["cards"] if c["ref"] == "one-v1"]
    assert card["status"] == "conflict" and "your project changed in the same places since" in card["now"]
    item = next(n for n in versioncontrol.needs(plain(w)) if "one plan" in n["title"])
    assert "ready to add" not in item["text"] and "changes the same places" in item["text"]
    assert [b["label"] for b in item["buttons"]] == ["Let me try it first", "Have them settle it", "Have it changed", "Set it aside"]
    before = head(w.alpha_repo)
    with pytest.raises(VersionError, match="changes the same places") as e:
        closing.merge(plain(w), one, Truth())
    assert e.value.files == ("src/a.py",)
    assert head(w.alpha_repo) == before and planruns.get(one.id).status == "done" and not fake.requests, "a model was asked"
    git(w.alpha_repo, "revert", "--no-edit", "HEAD")
    assert planpage.detail(plain(w), "one-v1")["status"] == "ready", "main moved back, and it's still said to conflict"


def test_a_plan_whose_fit_cant_be_tried_isnt_said_to_be_ready(pair, monkeypatch) -> None:
    w, _one, _other = pair

    def broken(*_a):
        raise worktree.WorktreeError("git couldn't read the branch")

    monkeypatch.setattr(worktree, "conflicts", broken)
    page = planpage.detail(plain(w), "one-v1")
    assert page["status"] == "unchecked" and "couldn't read the branch" in page["why"]


def test_a_check_that_runs_out_of_time_says_nothing_about_the_plan(pair) -> None:
    from daedalus.sandbox.runner import RunResult

    w, one, _other = pair
    (w.alpha_repo / "src/mine.py").write_text("X = 1\n")
    git(w.alpha_repo, "add", "src/mine.py")
    git(w.alpha_repo, "commit", "-q", "-m", "mine")
    before = head(w.alpha_repo)
    with pytest.raises(VersionError, match="took too long"):
        closing.merge(plain(w), one, lambda *a, **k: RunResult(-9, "", "", 300.0, True))
    assert head(w.alpha_repo) == before and planruns.get(one.id).status == "done"


def test_only_a_finished_plan_merges_from_its_page(two) -> None:  # noqa: F811
    """Break 2 target."""
    plan(two, t1={"max_iterations": 1})
    run = runner_for(two, ByTask({"t1": turn(*writes(a="A = 5")), "t2": turn(*writes(b="B = 0"))}), Several(), Truth()).run("mathx")
    assert run.status == "failed" and "merge" not in act_of(two, "mathx-v1")
    before = head(two.alpha_repo)
    reg, calls = spy_registry()
    srv = make_server(two, ByTask({}), registry=reg)
    with client(srv) as c, tab(c) as (ws, _):
        ws.send_json({"v": 1, "type": "action", "id": "m1", "name": "wt_merge", "args": {"slug": run.wt_slug}})
        done = until(ws, lambda m: m["type"] in ("action_done", "confirm_request"), timeout=20)
        assert calls == [] and done["type"] == "action_done", "an unfinished plan's merge reached the command"
    assert not done["ok"]
    assert "isn't finished" in said(done) and head(two.alpha_repo) == before


def test_merging_on_the_page_settles_the_item_and_leaves_no_copies(two) -> None:  # noqa: F811
    """Break 3 target."""
    plan(two)
    srv, _ = several(two, {"t1": turn(*writes(a="A = 0")), "t2": turn(*writes(b="B = 0"))})
    with client(srv) as c, tab(c) as (ws, _):
        c.get("/api/graph", headers=BEARER)
        run_it(ws)
        finish(ws)
        item = on_versions(plain(two))
        merge = c.get("/api/plan_page?plan=mathx-v1", headers=BEARER).json()["actions"]["merge"]
        assert waiting.listed(plain(two)) == [] and item["buttons"][0]["do"] == "add"
        assert action(ws, "wt_merge", {"slug": merge["slug"]}, aid="m1")["ok"]
        assert versioncontrol.needs(plain(two)) == [], "it still waits for him"
        gone = agents_when(ws, lambda m: not m["versions"], timeout=30)
        page = c.get("/api/plan_page?plan=mathx-v1", headers=BEARER).json()
    assert gone["items"] == [] and page["status"] == "merged"
    assert "merge" not in page["actions"] and "discard" not in page["actions"]
    assert worktree.records("alpha") == {} and "agent/" not in git(two.alpha_repo, "branch", "--list")


# Discarding -------------------------------------------------------------------------------------------------------------

def test_unmerged_work_goes_only_when_the_plans_name_is_typed(pair) -> None:
    """Break 4 target: checked by the server, whatever the page did."""
    w, one, _other = pair
    reg, calls = spy_registry()
    srv = make_server(w, ByTask({}), registry=reg)
    what = act_of(w, "one-v1")["discard"]
    assert what["type"] == "one-v1" and "saved change" in what["note"]
    with client(srv) as c, tab(c) as (ws, _):
        for n, typed in enumerate([None, "", "one", one.wt_slug, "other-v1", "ONE-V1"]):
            refused = action(ws, "discard", {"plan": "one-v1", **({} if typed is None else {"typed": typed})}, aid=f"d{n}")
            assert not refused["ok"], f"{typed!r} was enough to throw work away"
        assert calls == [] and worktree.get("alpha", one.wt_slug)
        done = action(ws, "discard", {"plan": "one-v1", "typed": "one-v1"}, aid="ok")
    assert done["ok"] and calls == [("/wt", f"drop {one.wt_slug} --force")]
    assert one.wt_slug not in worktree.records("alpha") and one.branch not in git(w.alpha_repo, "branch", "--list")
    page = planpage.detail(plain(w), "one-v1")
    assert page["label"] == describe.PLAN_STATUSES["discarded"][0] and "discard" not in page["actions"]
    assert [n["key"] for n in versioncontrol.needs(plain(w))] == [f"plan:{_other.id}"], "the other one no longer waits for him"


def test_the_command_refuses_too_and_a_running_plan_is_never_discarded(pair) -> None:
    w, one, _other = pair
    with pytest.raises(RunError, match="isn't in your project"):
        closing.discard(plain(w), one)
    with planruns.claim("alpha", one.id), pytest.raises(RunError, match="Stop it first"):
        closing.discard(plain(w), planruns.get(one.id), force=True)
    assert worktree.get("alpha", one.wt_slug)


# Leftover copies --------------------------------------------------------------------------------------------------------

def test_cleaning_up_never_deletes_what_main_doesnt_have(pair) -> None:
    """Break 5 target: at startup, copies no plan needs. Only one with nothing of its own goes; the rest are named."""
    w, one, _other = pair
    made = {s: worktree.create(plain(w), s).record for s in ("plan-gone-v1", "plan-dirty-v1", "plan-ahead-v1", "my-own")}
    (Path(made["plan-dirty-v1"].path) / "src/a.py").write_text("A = 'half done'\n")
    (Path(made["plan-ahead-v1"].path) / "src/z.py").write_text("Z = 1\n")
    git(made["plan-ahead-v1"].path, "add", "-A")
    git(made["plan-ahead-v1"].path, "commit", "-q", "-m", "z")
    srv, _ = several(w, {})
    srv.app.reconcile_plan_runs()
    left = worktree.records("alpha")
    assert "plan-dirty-v1" in left and (Path(made["plan-dirty-v1"].path) / "src/a.py").read_text() == "A = 'half done'\n", \
        "a copy with uncommitted changes was deleted"
    assert "plan-ahead-v1" in left, "a copy with commits main doesn't have was deleted"
    assert "plan-gone-v1" not in left, "an empty copy that no plan needs stayed"
    assert "my-own" in left, "his own worktree isn't a leftover"
    assert {"plan-one-v1", "plan-other-v1"} <= set(left), "a plan that can still be merged lost its work"
    removed, kept = closing.tidy(plain(w))
    assert removed == [] and {c.slug: (c.commits, c.files) for c in kept} == {
        "plan-dirty-v1": (0, 1), "plan-ahead-v1": (1, 0), "my-own": (0, 0)}
    _heading, *named = planpage.cards(plain(w))["leftovers"]
    assert [n.split(":")[0] for n in named] == [c.slug for c in kept], "and the Plans page names each one"


def test_startup_tells_him_what_was_kept(pair) -> None:
    w, *_ = pair
    rec = worktree.create(plain(w), "plan-dirty-v1").record
    (Path(rec.path) / "src/a.py").write_text("A = 3\n")
    srv, _ = several(w, {})
    srv.app.reconcile_plan_runs()
    with client(srv) as c, tab(c) as (ws, _):
        m = until(ws, lambda m: m["type"] == "notice" and "plan-dirty-v1" in m["html"], timeout=5)
    assert "1 file with unsaved changes" in text_of([m])


def test_a_copy_he_is_coding_in_stays(pair) -> None:
    w, *_ = pair
    worktree.create(plain(w), "plan-x-v1")
    assert [c.slug for c in closing.tidy(plain(w), busy="plan-x-v1")[1]] == ["plan-x-v1"]


# The command layer ------------------------------------------------------------------------------------------------------

def test_every_action_on_the_page_runs_its_command_through_the_registry(pair) -> None:
    """Break 6 target."""
    w, _one, _other = pair
    p = plans.submit(plain(w), "claude", "third", {"title": "Third", "summary": "x", "spec": "[[spec]]", "decisions": [],
                                                  "tasks": [task("t1", after=[])]}, "Why.", daily_cap=1.0).proposal
    ready = act_of(w, "one-v1")
    waits = act_of(w, "third-v1")
    assert waits["approve"] == {"id": p.id} and waits["change"] == {"plan": "third-v1"}
    reached: list[tuple[str, str]] = []
    # Every command only notes that it was reached: whatever changes anyway went round it.
    srv = make_server(w, ByTask({}), registry={n: commands.Command(n, lambda app, a: reached.append((a.name, a.rest))) for n in commands.REGISTRY})
    with client(srv) as c, tab(c) as (ws, _):
        for n, (name, args) in enumerate([
                ("approve", {"plan": p.id, "picks": []}), ("change", {"plan": "third-v1", "text": "fewer parts"}), ("reject", {"plan": p.id, "reason": "too big"}),
                ("wt_merge", {"slug": ready["merge"]["slug"]}), ("discard", {"plan": "one-v1", "typed": "one-v1"})]):
            action(ws, name, args, aid=f"a{n}")
            if name == "approve":  # it's answered at once, and goes on to start the plan
                idle_after_job(ws)
    assert reached == [("/approve", p.id), ("/run", "third-v1"), ("/change", "third-v1 fewer parts"), ("/reject", f"{p.id} too big"), ("/wt", "merge plan-one-v1"),
                       ("/wt", "drop plan-one-v1 --force")], "an action went round the command layer"
    assert len(worktree.records("alpha")) == 2 and queue.get(p.id).status == "pending"


def test_run_and_resume_go_through_the_registry_too(two) -> None:  # noqa: F811
    plan(two)
    reg, calls = spy_registry()
    srv = make_server(two, ByTask({}), registry=reg)
    srv.app.runner = Truth()
    run = act_of(two, "mathx-v1")["run"]
    assert (run["name"], run["blocked"]) == ("run", "")
    with client(srv) as c, tab(c) as (ws, _):
        page = c.get("/api/plan_page?plan=mathx-v1", headers=BEARER).json()["actions"]["run"]
        assert page["note"].startswith("Worst case: $"), "what it could cost is said before he presses it"
        action(ws, "run", run["args"])
    assert calls == [("/run", run["args"]["plan"])]


# ★ What the old Plans, Runs and Worktrees tabs could do, and where each lives now ---------------------------------------

HERE = "plans.js"
HOMES = [  # (the tab, what it could do, where it is now, the file that does it, the words there that prove it)
    ("Plans", "list plans by status", "the Plans page", HERE, "byRef.get(ref).finished"),
    ("Plans", "say how many wait for approval", "the count on the Plans link", "workspace.js", "m.plans_waiting"),
    ("Plans", "read the decisions", "a plan's page", HERE, '["decisions"'),
    ("Plans", "read the tasks, files, tests and limits", "a plan's page, What it was given", HERE, "d.words.asked"),
    ("Plans", "approve, with the tick", "a plan's page", HERE, '"approve"'),
    ("Plans", "reject, with a reason", "a plan's page", HERE, '"reject"'),
    ("Plans", "why it was rejected", "a plan's page, under its status", HERE, "d.why"),
    ("Plans", "what Claude read and was refused", "a plan's page, What Claude was given", HERE, "r.parts"),
    ("Plans", "changes from the version before", "a plan's page, Versions", HERE, "v.changes"),
    ("Plans", "the line by line difference", "a plan's page, Versions", HERE, "v.diff"),
    ("Plans", "the reasoning and the spec", "a plan's page, two links", HERE, "d.words.spec"),
    ("Plans", "the raw text", "a plan's page, at the bottom", HERE, "d.words.source"),
    ("Runs", "a run's status and why it stopped", "a plan's card and page", HERE, "d.problem"),
    ("Runs", "tries and cost against the limits", "a plan's page, each task", HERE, "t.facts"),
    ("Runs", "run and resume, or why not", "a plan's page", HERE, "run.blocked"),
    ("Runs", "stop", "a plan's page, and the orchestrator's window", HERE, "words.stop"),
    ("Runs", "watch each step, tool call and output live", "the agents' windows", "workspace.js", "log.refresh"),
    ("Runs", "what was checked after each try", "a plan's page, each try", HERE, "x.guards"),
    ("Runs", "a try's log", "a plan's page, each try", HERE, "x.log"),
    ("Runs", "the final tests' output", "a plan's page, under its status", HERE, "d.output"),
    ("Runs", "answer a check-in", "Decisions, and the plan's page", "questions.js", "choiceButtons"),
    ("Runs", "the ● in the title when one waits", "the workspace's title", "workspace.js", "titleWithBadge"),
    ("Worktrees", "commits ahead and uncommitted changes", "a plan's page, Discard", HERE, "discard.note"),
    ("Worktrees", "whether main has moved on", "a plan's page, beside Merge", HERE, "merge.note"),
    ("Worktrees", "the difference, by file", "a plan's page, What changed", HERE, "/api/plan_file"),
    ("Worktrees", "merge", "a plan's page, and Decisions", HERE, '"wt_merge"'),
    ("Worktrees", "drop, with the name typed when unmerged", "a plan's page, Discard", HERE, "typed.value.trim() === discard.type"),
    ("Worktrees", "list, diff, merge and drop one that no plan made", "ask the orchestrator", "acts:", "wt_list wt_diff wt_merge wt_drop"),
    ("Worktrees", "merge an unfinished plan, after a question", "ask the orchestrator", "acts:", "wt_merge"),
]


def test_everything_the_old_tabs_could_do_has_a_home() -> None:
    """Break 7 target. ★ One ability has none yet, on purpose: highlight-to-ask on a plan, which a later commit brings to
    the Plans page."""
    from daedalus.app import acts

    for old, what, where, home, proof in HOMES:
        if home == "acts:":
            missing = [a for a in proof.split() if a not in acts.ACTS]
        else:
            missing = [] if proof in (srv_mod.STATIC / home).read_text() else [proof]
        assert not missing, f"{old} could {what!r}; its new home, {where}, doesn't do it: {missing}"


def test_the_old_tabs_are_gone_with_what_only_they_used() -> None:
    js = "".join(f.read_text() for f in srv_mod.STATIC.glob("*.js"))
    for path in ("/api/plans", "/api/runs", "/api/worktrees", "/api/wt_diff"):
        assert f'"{path}' not in js and f"`{path}" not in js, path


def test_the_orchestrator_can_still_ask_to_merge_an_unfinished_plan(proj, fake) -> None:  # noqa: F811
    """The old tab's other way to merge: a card, his click, then the question with every task as it stands."""
    from test_cards import act_call, ask, of
    from test_run_integrity import _stopped_with_a_commit

    run = _stopped_with_a_commit(proj, fake)
    srv = make_server(proj, fake)
    before = head(proj.alpha_repo)
    with client(srv) as c, tab(c) as (ws, _):
        (card,) = of(ask(fake, ws, "merge it anyway", act_call("wt_merge", {"slug": run.wt_slug})), "card")
        ws.send_json({"v": 1, "type": "card_response", "id": card["id"], "choice": "do"})
        asked = until(ws, "confirm_request", timeout=20)
        assert asked["panel"] == "merge" and any("not finished" in f for f in asked["facts"]) and head(proj.alpha_repo) == before
        ws.send_json({"v": 1, "type": "confirm_response", "id": asked["id"], "answer": "y"})
        assert until(ws, "card_done", timeout=30)["status"] == "done"
    assert head(proj.alpha_repo) != before and planruns.get(run.id).closed


def test_a_plan_the_cap_would_stop_at_once_cant_be_run_or_resumed(two, monkeypatch) -> None:  # noqa: F811
    """Break 22g/5 target: the button is off, it says why, and the server refuses too."""
    from daedalus.terminal import planrun

    plan(two)
    monkeypatch.setattr(planrun, "room_today", lambda cfg: 0.01)
    assert "today's cap is used up" in act_of(two, "mathx-v1")["run"]["blocked"].lower(), "Run is offered"
    run = runner_for(two, ByTask({}), Several(), Truth()).run("mathx")
    assert run.stop_reason == "daily_cap"
    assert "today's cap is used up" in act_of(two, "mathx-v1")["run"]["blocked"].lower(), "Resume is offered, and would stop at once"
    srv, _ = several(two, {})
    with client(srv) as c, tab(c) as (ws, _):
        assert "Nothing was started" in said(action(ws, "resume", {"plan": "mathx-v1"}))
    monkeypatch.setattr(planrun, "room_today", lambda cfg: 0.5)
    assert act_of(two, "mathx-v1")["run"]["blocked"] == ""
