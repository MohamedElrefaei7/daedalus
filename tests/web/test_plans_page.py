"""Commit 20a: the Plans page. What it says comes from the records, it shows only this project's plans, and an address
opens a view and does nothing else."""

from __future__ import annotations

import os
import subprocess
import time

import pytest
from core_conftest import git, vault_digest, write_raw
from parallel import ByTask, writes
from test_loop import plain, proj, turn  # noqa: F401  (proj is a fixture)
from test_orchestrator import open_question
from test_parallel import plan, two  # noqa: F401  (two is a fixture)
from test_plans_panel import submitted
from test_several import BEARER, several
from test_waiting_list import a_run
from web_helpers import client, make_server, spy_registry, tab

from daedalus.app import describe, planpage, waiting
from daedalus.core import items, planruns, queue, tools
from daedalus.core.apply import reject
from daedalus.terminal import planrun


def ran(w, scripts, **tasks) -> planruns.PlanRun:
    """The plan, run through the real loop in this thread."""
    from test_parallel import Several, runner_for
    from test_several import Truth

    plan(w, **tasks)
    return runner_for(w, ByTask(scripts), Several(), Truth()).run("mathx")


def the_card(w, ref: str = "mathx-v1") -> dict:
    return next(c for c in planpage.cards(plain(w))["cards"] if c["ref"] == ref)


@pytest.fixture
def one_failed(two) -> planruns.PlanRun:  # noqa: F811
    """t1 never makes its test pass and runs out of tries; t2 is done."""
    return ran(two, {"t1": turn(*writes(a="A = 5"), done="tried 5"), "t2": turn(*writes(b="B = 0"))}, t1={"max_iterations": 1})


# The records, never the summary -------------------------------------------------------------------------------------

def test_the_status_and_the_tasks_are_the_records_whatever_the_brief_says(two, one_failed) -> None:  # noqa: F811
    """Break 1 target."""
    items.set_brief(one_failed.id, "All done. Every task passed.")
    card, page = the_card(two), planpage.detail(plain(two), "mathx-v1")
    assert card["status"] == page["status"] == "revise", "the page took the brief's word for the status"
    assert [t["state"].split(":")[0] for t in page["tasks"]] == ["Failed", "Done"], "the task list took the brief's word"
    assert "Failed" in card["tasks"][0] and page["stands"]["text"] == "All done. Every task passed.", "and the brief is shown, as its words"
    assert "1 of 1 try" in page["tasks"][0]["facts"] and "$" in page["tasks"][0]["facts"]
    (tried,) = page["tasks"][0]["tries"]
    assert "not done" in tried["text"] and [g["text"] for g in tried["guards"] if not g["held"]] == [
        "Its work doesn't fit with the others' finished work."], "a try that was sent back shows only ticks"
    assert tried["window"]["agent"] == "backend" and tried["window"]["part"] == f"{one_failed.id}:t1:1"


def test_a_brief_from_before_the_latest_try_says_so(two, one_failed) -> None:  # noqa: F811
    """Break 2 target."""
    items.set_brief(one_failed.id, "Both are at work.")
    fresh = planpage.detail(plain(two), "mathx-v1")["stands"]
    assert not fresh["stale"] and fresh["note"].startswith("The orchestrator wrote this on ")
    with queue.connect() as con:
        con.execute("UPDATE briefs SET updated_at = '2026-01-02T03:04:05.000Z'")
    old = planpage.detail(plain(two), "mathx-v1")["stands"]
    assert old["stale"] and "before the latest try" in old["note"], "an old summary doesn't say it's old"
    assert old["text"].startswith("1 of 2 tasks done."), "the old summary is still what's read"
    assert "before the latest try" in the_card(two)["stands_note"], "nor does its card"


def test_a_summary_from_before_main_moved_is_old_everywhere(two) -> None:  # noqa: F811
    """Break 23.0/5 target: the plan's page and card, the window's summary and the merge item's own."""
    plan(two)
    srv, _fake = several(two, {"t1": turn(*writes(a="A = 2")), "t2": turn(*writes(b="B = 0"))})
    srv.app.run_plan("mathx")
    run = planruns.latest("alpha")
    (item,) = [i for i in waiting.listed(srv.app.session) if i["kind"] == "merge"]
    items.set_brief(run.id, "Ready for you.")
    items.summarize("alpha", item["id"], "Merge it.")

    def shown() -> tuple[str, str, str]:
        (i,) = [i for i in waiting.listed(srv.app.session) if i["kind"] == "merge"]
        return planpage.detail(srv.app.session, "mathx-v1")["stands"]["text"], waiting.brief(srv.app.session), i["summary"]

    assert shown() == ("Ready for you.", "Ready for you.", "Merge it.")
    commit_later(two, "vault/logs/x.md", "a note\n")
    assert shown() == ("Ready for you.", "Ready for you.", "Merge it."), "a note isn't code"
    commit_later(two, "src/other.py", "X = 1\n")
    said, window, mine = shown()
    assert said.startswith("2 of 2 tasks done") and window == mine == "", "a summary from before main moved is shown as if it held"
    (item,) = [i for i in waiting.listed(srv.app.session) if i["kind"] == "merge"]
    assert "before main's code changed" in item["summary_note"] and "before main's code changed" in the_card(two)["stands_note"]


def commit_later(w, rel: str, text: str) -> None:
    """A commit on main in a minute's time: git keeps whole seconds."""
    p = w.alpha_repo / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    at = f"{int(time.time()) + 60} +0000"
    subprocess.run(["git", "-C", str(w.alpha_repo), "add", rel], check=True)
    subprocess.run(["git", "-C", str(w.alpha_repo), "commit", "-qm", "later", "--", rel], check=True,
                   env={**os.environ, "GIT_COMMITTER_DATE": at, "GIT_AUTHOR_DATE": at})


def test_a_merged_plans_summary_is_old_until_its_written_again(two) -> None:  # noqa: F811
    """Break 23.0/5 target. The orchestrator is told, so it writes a new one."""
    plan(two)
    srv, _fake = several(two, {"t1": turn(*writes(a="A = 2")), "t2": turn(*writes(b="B = 0"))})
    srv.app.run_plan("mathx")
    run = planruns.latest("alpha")
    items.set_brief(run.id, "Waiting for your merge.")
    told = []
    srv.app.orchestrator.wake = lambda text, plan_run, *_a: told.append((text, plan_run))
    srv.app.merge_worktree("alpha", run.wt_slug)
    stands = planpage.detail(srv.app.session, "mathx-v1")["stands"]
    assert "Waiting" not in stands["text"] and "before the plan was merged" in stands["note"]
    assert [(p, "Write your summary" in t) for t, p in told] == [(run.id, True)], "nobody asked for a new one"
    items.set_brief(run.id, "Merged.")
    assert planpage.detail(srv.app.session, "mathx-v1")["stands"]["text"] == "Merged."


def test_with_no_brief_it_says_what_the_records_hold_and_that_it_did(two, one_failed) -> None:  # noqa: F811
    stands = planpage.detail(plain(two), "mathx-v1")["stands"]
    assert stands["text"].startswith("1 of 2 tasks done. t1 failed: ") and stands["note"] == describe.STANDS_MADE


def test_an_older_plan_still_has_a_page(gworld, fake) -> None:
    """Break 3 target: approved before titles, summaries and roles, and never run."""
    write_raw(gworld.alpha, "plans/early-days-v1.md", """---
type: plan
status: accepted
created: 2026-11-28
source: claude
spec: "[[usgs-fetcher]]"
related: ["[[usgs-fetcher]]"]
shared_refs: []
project_refs: []
decisions: []
tasks:
  - {id: t1, summary: Add x, files: [src/x.py], red_test: some prose about a test, done_when: pytest -q, max_iterations: 3, budget_usd: 0.1}
---
# early-days v1

## Context and non-obvious decisions

It was the first one.
""")
    with client(make_server(gworld, fake)) as c:
        got = c.get("/api/plan_cards", headers=BEARER)
        assert got.status_code == 200, got.text
        (card,) = got.json()["cards"]
        assert (card["title"], card["status"]) == ("Early days", "revise")
        page = c.get("/api/plan_page?plan=early-days-v1", headers=BEARER)
        assert page.status_code == 200, page.text
        assert page.json()["tasks"][0]["state"] == "Not started" and page.json()["stands"]["made"]


# Every status -------------------------------------------------------------------------------------------------------

def test_each_status_comes_from_the_records(two) -> None:  # noqa: F811
    asked = plan(two)
    assert the_card(two)["status"] == "needs_you", "approved and not run"
    run = a_run(two, "running")
    with queue.connect() as con:
        con.execute("UPDATE plan_runs SET plan_change_id = ?, slug = 'mathx' WHERE id = ?", (planpage.find(plain(two), "mathx-v1")[1].id, run.id))
    (queue.STATE_ROOT / "worktrees.json").write_text('{"alpha": {"plan-old-v1": {"slug": "plan-old-v1", "project": "alpha", "path": "/x", "branch": "agent/plan-old-v1", "base": "0"}}}')
    seen = {}
    with planruns.claim("alpha", run.id):
        seen["running"] = the_card(two)["status"]
        items.hand_over(open_question(two, plan_run=run.id))
        seen["asked"] = the_card(two)["status"]
    for status, reason in (("done", None), ("stopped", "interrupted"), ("failed", "needs_revision")):
        planruns.set_run(run.id, status, reason=reason)
        seen[status] = the_card(two)["status"]
    assert seen == {"running": "progress", "asked": "needs_you", "done": "ready", "stopped": "needs_you", "failed": "revise"}, asked


def test_waiting_and_rejected_plans_and_the_order_of_the_page(gworld, fake) -> None:
    first = submitted(gworld)
    assert the_card(gworld)["status"] == "pending"
    reject(first.id, "too big")
    (card,) = planpage.cards(gworld.session)["cards"]
    assert card["status"] == "rejected" and card["finished"] and "too big" in card["why"]
    order = list(describe.PLAN_STATUSES)
    assert order[:10] == ["needs_you", "setup", "progress", "ready", "unchecked", "conflict", "revise", "pending", "merged", "rejected"]


# Only this project's, and only to look at -----------------------------------------------------------------------------

def test_another_projects_plan_is_never_here(gworld, fake) -> None:
    """Break 4 target."""
    p = submitted(gworld)
    with queue.connect() as con:
        con.execute("UPDATE proposals SET vault = 'beta' WHERE id = ?", (p.id,))
    with client(make_server(gworld, fake)) as c:
        assert c.get("/api/plan_cards", headers=BEARER).json()["cards"] == [], "another project's plan is on the page"
        for path in ("plan_page?plan=mathx-v1", f"plan_page?plan={p.id}", "plan_text?plan=mathx-v1", "plan_file?plan=mathx-v1&path=src/a.py"):
            got = c.get(f"/api/{path}", headers=BEARER)
            assert got.status_code == 404 and "in this project" in got.json()["error"], "another project's plan opened"


def test_an_address_only_opens_a_view(gworld, fake) -> None:
    """Break 6 target: nothing in an address reaches the command layer or changes anything."""
    p = submitted(gworld)
    reg, calls = spy_registry()
    before = vault_digest(gworld.alpha)
    with client(make_server(gworld, fake, registry=reg)) as c, tab(c):
        for path in ("/plans", "/plans/mathx-v1", f"/plans/mathx-v1?approve={p.id}&accept=1", "/plans/mathx-v1?do=merge#run"):
            got = c.get(path)
            assert got.status_code == 200 and "/static/workspace.js" in got.text
            assert c.post(path, headers=BEARER).status_code in (403, 405)
        for path in (f"/api/plan_page?plan=mathx-v1&approve={p.id}", "/api/plan_cards?run=mathx-v1"):
            assert c.get(path, headers=BEARER).status_code == 200
    assert calls == [] and queue.get(p.id).status == "pending" and vault_digest(gworld.alpha) == before, "an address did something"


def test_the_page_reads_only_the_path_of_its_address() -> None:
    """Break 6 target, on the page: the query is never read, and the fragment only by the token's own code."""
    from daedalus.web.server import STATIC

    for f in (*STATIC.glob("*.js"),):
        if f.name in ("token.js", "boot.js"):
            continue
        text = f.read_text()
        for word in ("location.search", "location.hash", "URLSearchParams", "searchParams"):
            assert word not in text, f"{f.name} reads more of the address than its path"


# What changed ---------------------------------------------------------------------------------------------------------

def test_what_changed_and_its_diffs_before_and_after_the_merge(two) -> None:  # noqa: F811
    run = ran(two, {"t1": turn(*writes(a="A = 0  # <img src=x>")), "t2": turn(*writes(b="B = 0"))})
    assert run.status == "done" and the_card(two)["status"] == "ready"
    s = plain(two)
    files = planpage.detail(s, "mathx-v1")["files"]
    assert files == [{"path": "src/a.py", "text": "src/a.py: 1 added, 1 removed"}, {"path": "src/b.py", "text": "src/b.py: 1 added, 1 removed"}]
    diff = planpage.file_diff(s, "mathx-v1", "src/a.py")
    assert [ln["text"] for ln in diff["lines"] if ln["kind"] == "add"] == ["+A = 0  # <img src=x>"]
    for path in ("../../etc/passwd", "vault/CONTEXT.md", "pyproject.toml", "/etc/passwd"):
        with pytest.raises(planpage.panels.PanelError):
            planpage.file_diff(s, "mathx-v1", path)
    git(two.alpha_repo, "merge", "-q", "--no-ff", "-m", "merge", run.branch)
    planrun.reconcile_merged(s)
    after = planpage.detail(s, "mathx-v1")
    assert after["status"] == "merged" and after["files"] == files, "a merged plan still says what it changed"


def test_its_notes_decisions_and_answers_are_on_its_page(two) -> None:  # noqa: F811
    from daedalus.core import accept, activity

    run = ran(two, {"t1": turn(*writes(a="A = 0")), "t2": turn(*writes(b="B = 0"))})
    m = items.hand_over(open_question(two, "What does an empty list print?", plan_run=run.id))
    other = items.hand_over(open_question(two, "Something from no plan?"))
    items.save_for_claude(m.item, "worth a second opinion")
    items.suggest("alpha", m.item, "Exit 1")
    with activity.mohamed():
        accept.answer_message(plain(two), m.item, "Print nothing")
    page = planpage.detail(plain(two), "mathx-v1")
    mine = page["decisions"][-1]
    assert "What does an empty list print?" in mine["text"] and "Print nothing" in mine["text"] and mine["ref"].startswith("[[")
    (saved,) = page["saved"]
    assert saved["answer"] == "Exit 1" and saved["suggested"], "settled since, and still there"
    assert "Something from no plan?" not in str(page) and other.item


def test_the_whole_plan_is_rendered_as_untrusted_text(gworld, fake) -> None:
    """Break 5 target, on the server: the one place a plan's text is HTML."""
    from daedalus.core import plans
    from test_plans_panel import BODY, good, plan_world

    plan_world(gworld)
    plans.submit(gworld.session, "claude", "mathx", good(), BODY + "\n<img src=x onerror=alert(1)> [x](javascript:alert(1))\n", daily_cap=1.0)
    with client(make_server(gworld, fake)) as c:
        html = c.get("/api/plan_text?plan=mathx-v1", headers=BEARER).json()["html"]
    assert "<img" not in html and "&lt;img" in html and 'href="javascript' not in html


def test_an_earlier_version_stays_while_its_work_does(two) -> None:  # noqa: F811
    run = ran(two, {"t1": turn(*writes(a="A = 0")), "t2": turn(*writes(b="B = 0"))})
    from daedalus.core import plans

    v1 = planpage.find(plain(two), "mathx-v1")[1]
    fm = plans._fm_of(queue.get(v1.id).content)
    plans.revise(plain(two), "claude", "mathx", {k: fm[k] for k in ("title", "summary", "spec", "decisions", "tasks")}, "Again.", daily_cap=1.0)
    got = {c["ref"]: c["status"] for c in planpage.cards(plain(two))["cards"]}
    assert got == {"mathx-v2": "pending", "mathx-v1": "ready"}
    page = planpage.detail(plain(two), "mathx-v1")
    assert page["newer"]["ref"] == "mathx-v2" and [v["here"] for v in page["versions"]] == [False, True]
    git(two.alpha_repo, "merge", "-q", "--no-ff", "-m", "merge", run.branch)
    assert [c["ref"] for c in planpage.cards(plain(two))["cards"]] == ["mathx-v2"]


def test_a_link_reaches_the_window_at_that_try(two) -> None:  # noqa: F811
    from daedalus.app import workspace

    srv, _ = several(two, {})
    run = ran(two, {"t1": turn(*writes(a="A = 0")), "t2": turn(*writes(b="B = 0"))})
    tools.list_files(plain(two), "alpha")
    first = workspace.transcript(srv.app.session, "backend", back_to=(run.id, "t1", 1))
    assert any(e.get("part") == f"{run.id}:t1:1" for e in first["entries"]), "the try isn't in what the window loads"
