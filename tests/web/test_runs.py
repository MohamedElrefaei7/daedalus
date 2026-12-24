"""The runs panel, the live view, check-ins as panels, and worktrees in the browser (commit 14c). Scripted DeepSeek
and a scripted sandbox runner, as the coding-loop tests use; real worktrees, commits and merges."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import httpx2
from core_conftest import git, head
from fakes import chunk, usage
from test_baselines import IMPL, NEW_TASK, counterfactual, real_test
from test_chat import Gated
from test_loop import Runner, proj, pytest_out, turn  # noqa: F401  (proj is a fixture)
from test_planrun import RED, make_plan, runner_for, task
from test_loop import UI
from test_run_integrity import CONFTEST, PASSES, _stopped_with_a_commit, claim, claim_turn
from web_helpers import (TOKEN, action, any_of, client, idle_after_job, make_server, spy_registry, tab, text_of, until)

from daedalus.app import panels
from daedalus.core import activity, planruns, worktree
from daedalus.sandbox.exec import spawn
from daedalus.terminal import ledger

BEARER = {"authorization": f"Bearer {TOKEN}"}
EVIL = "\x1b[31mFAILED\x1b[0m test_x <img src=x onerror=alert(1)>\x07\n1 failed, 1 passed in 0.01s\n"


def second_plan(w, slug):
    """Another approved plan, without make_plan's spec commit (one is already there)."""
    from test_planrun import plain

    from daedalus.core import plans

    fm = {"title": f"{slug} plan", "summary": f"The {slug} CLI.", "spec": "[[spec]]",
          "decisions": [{"category": "interface", "choice": f"{slug} CLI", "basis": "new"}],
          "tasks": [task("t1")]}
    p = plans.submit(plain(w), "claude", slug, fm, "Why.", session_cap_usd=1.0).proposal
    plans.approve_plan(plain(w), p.id, session_cap_usd=1.0)
    return p


def server(w, fake, runner, **kw):
    srv = make_server(w, fake, **kw)
    srv.app.runner = runner
    return srv


def confirm_after(ws, seen):
    return until(ws, lambda m: m["type"] == "confirm_request", timeout=30, seen=seen)


# B3, B4: the live view and a config check-in --------------------------------------------------------------

def test_a_run_shows_live_with_its_guards_and_a_config_check_in_panel(proj, fake) -> None:
    make_plan(proj, task("t1", max_iterations=2))
    fake.responses += [*turn(CONFTEST, done="tweaked conftest")]
    reg, calls = spy_registry()
    srv = server(proj, fake, Runner(RED, RED, RED), registry=reg)
    with client(srv) as c, tab(c) as (ws, _):
        seen: list[dict] = []
        ws.send_json({"v": 1, "type": "action", "id": "r1", "name": "run", "args": {"plan": "mathx"}})
        asked = confirm_after(ws, seen)
        progress = {m["kind"]: m["data"] for m in any_of(seen, "run_progress")}
        assert asked["panel"] == "checkin" and asked["choices"] == ["c", "r", "s"]  # ★ exactly the confirm's
        assert progress["run"]["plan"] == "mathx-v1" and progress["task"]["task"] == "t1"
        assert progress["iteration_start"]["n"] == 1 and progress["iteration_start"]["of"] == 2
        it = progress["iteration"]
        g = it["guards_table"]
        assert it["n"] == 1 and it["config"] == ["tests/conftest.py"] and it["log"] == "alpha:logs/plan-mathx-v1-t1-01.md"
        assert g["done_when"] == "pytest -q" and g["exit_code"] == 1 and g["baseline"].startswith("done_when baseline: collected 2")
        assert g["skipped"] == [0, 0] and g["red_test"] == "red" and g["counterfactual"] is None
        assert [x["name"] for x in it["guards"]][:2] == ["exit", "collected"]
        ck = progress["checkin"]
        assert ck["kind"] == "config" and ck["why"] == "config changed: tests/conftest.py"
        assert "+# a config edit: checks in at once" in ck["net_config_diff"]
        assert any(m["type"] == "tool_call" and m["label"].startswith("→ write_code") for m in seen)
        ws.send_json({"v": 1, "type": "confirm_response", "id": asked["id"], "answer": "s"})
        done = until(ws, lambda m: m["type"] == "action_done" and m["id"] == "r1", timeout=30)
        runs = c.get("/api/runs", headers=BEARER).json()
    assert done["ok"] and calls == [("/run", "mathx")]
    (run,) = runs["runs"]
    assert (run["status"], run["stop_reason"], run["resumable"]) == ("stopped", "checkin", True)
    assert run["tasks"][0]["iterations"] == 1 and run["tasks"][0]["max_iterations"] == 2


def test_redirect_asks_for_guidance_in_a_panel(proj, fake) -> None:
    make_plan(proj, task("t1", max_iterations=2))
    fake.responses += [*turn(CONFTEST, done="tweaked conftest"), *turn(done="try two")]
    srv = server(proj, fake, Runner(RED, RED, RED, RED))
    with client(srv) as c, tab(c) as (ws, _):
        seen: list[dict] = []
        ws.send_json({"v": 1, "type": "action", "id": "r1", "name": "run", "args": {"plan": "mathx"}})
        first = confirm_after(ws, seen)
        assert first["panel"] == "checkin" and first["choices"] == ["c", "r", "s"]
        ws.send_json({"v": 1, "type": "confirm_response", "id": first["id"], "answer": "r"})
        guidance = confirm_after(ws, seen)
        assert (guidance["panel"], guidance["choices"]) == ("guidance", [])
        ws.send_json({"v": 1, "type": "confirm_response", "id": guidance["id"], "answer": "keep conftest as is"})
        until(ws, lambda m: m["type"] == "action_done" and m["id"] == "r1", timeout=30)
    asked = [m["content"] for b in fake.bodies() for m in b["messages"] if m.get("role") == "user"]
    assert any("keep conftest as is" in text for text in asked), "the guidance went into the next iteration"


def test_resume_from_the_panel_continues_a_stopped_run(proj, fake) -> None:
    """Resume runs /run again: a run stopped at a config check-in is asked that check-in again (commit 15 A), and
    Continue on an iteration that wasn't done goes on to the next one."""
    make_plan(proj, task("t1", max_iterations=2))
    fake.responses += [*turn(CONFTEST, done="tweaked conftest")]
    runner_for(proj, fake, UI(("stop", None)), Runner(RED, RED, RED)).run("mathx")  # stopped at the check-in
    fake.responses += [*turn(done="try two")]
    model_calls = len(fake.requests)
    reg, calls = spy_registry()
    srv = server(proj, fake, Runner(RED), registry=reg)
    with client(srv) as c, tab(c) as (ws, _):
        rerun = action(ws, "run", {"plan": "mathx"}, aid="run")
        assert rerun["ok"] is False and "already has a run" in text_of([{"type": "notice", "html": rerun["html"]}])
        seen: list[dict] = []
        ws.send_json({"v": 1, "type": "action", "id": "r1", "name": "resume", "args": {"plan": "mathx"}})
        again = confirm_after(ws, seen)
        assert (again["panel"], again["choices"]) == ("checkin", ["c", "r", "s"]), "the held check-in, asked again"
        assert len(fake.requests) == model_calls, "asked again with no model call"
        ws.send_json({"v": 1, "type": "confirm_response", "id": again["id"], "answer": "c"})
        done = until(ws, lambda m: m["type"] == "action_done" and m["id"] == "r1", timeout=30, seen=seen)
    assert done["ok"] and calls == [("/run", "mathx")]
    assert [m["data"]["n"] for m in any_of(seen, "run_progress") if m["kind"] == "iteration_start"] == [2]
    t1 = planruns.tasks(planruns.latest("alpha").id)[0]
    assert (t1.iterations, t1.stop_reason) == (2, "max_iterations")


def test_the_config_check_in_says_restored_over_an_empty_net_diff(proj, fake) -> None:
    """Break 10 target: 12b's wording, through the panel's data."""
    pp = proj.alpha_repo / "pyproject.toml"
    pp.write_text("[project]\nname = 'alpha'\n")
    git(proj.alpha_repo, "add", "pyproject.toml")
    git(proj.alpha_repo, "commit", "-q", "-m", "pyproject")
    original = pp.read_text()
    make_plan(proj, task("t1", **{**NEW_TASK, "files": ["pyproject.toml", "tests/test_new.py"]}))
    wrong = ("write_code", {"rel_path": "pyproject.toml", "content": original + "# wrong\n"})
    back = ("write_code", {"rel_path": "pyproject.toml", "content": original})
    fake.responses += [*turn(real_test(), IMPL, wrong, back, done="tried a value, put it back")]
    srv = server(proj, fake, Runner(pytest_out(passed=1), cf=counterfactual))
    with client(srv) as c, tab(c) as (ws, _):
        seen: list[dict] = []
        ws.send_json({"v": 1, "type": "action", "id": "r1", "name": "run", "args": {"plan": "mathx"}})
        asked = confirm_after(ws, seen)
        ck = [m["data"] for m in any_of(seen, "run_progress") if m["kind"] == "checkin"][-1]
        ws.send_json({"v": 1, "type": "confirm_response", "id": asked["id"], "answer": "s"})
        until(ws, lambda m: m["type"] == "action_done", timeout=30)
    assert ck["net_config_diff"].strip() == ""
    assert ck["why"] == "config edited and restored, no net change: pyproject.toml"


def test_a_satisfied_check_in_is_a_panel_with_its_evidence_and_checks(proj, fake) -> None:
    make_plan(proj, task("t1", **NEW_TASK))
    fake.responses += [*claim_turn(real_test("def test_new():\n    pass\n"), claim())]
    srv = server(proj, fake, Runner(PASSES, pytest_out(passed=3), cf=lambda tmp: PASSES))
    with client(srv) as c, tab(c) as (ws, _):
        seen: list[dict] = []
        ws.send_json({"v": 1, "type": "action", "id": "r1", "name": "run", "args": {"plan": "mathx"}})
        asked = confirm_after(ws, seen)
        sat = [m["data"] for m in any_of(seen, "run_progress") if m["kind"] == "satisfied"][-1]
        assert (asked["panel"], asked["choices"]) == ("satisfied", ["a", "s"])  # ★ exactly the confirm's
        assert sat["evidence"] == "the test passes at the start commit without any change"
        names = {g["name"] for g in sat["guards"]}
        assert {"red_test_exists", "passes_at_base", "only_tests_changed"} <= names
        ws.send_json({"v": 1, "type": "confirm_response", "id": asked["id"], "answer": "a"})
        until(ws, lambda m: m["type"] == "action_done", timeout=30)
    assert planruns.tasks(planruns.latest("alpha").id)[0].status == "satisfied_at_base"


# B3: run output is untrusted ----------------------------------------------------------------------------

def test_run_output_is_never_live_html(proj, fake) -> None:
    """Break 3 target: escape sequences and control characters dropped on the server; never inside HTML."""
    make_plan(proj, task("t1", max_iterations=1))
    fake.responses += [*turn(done="looked around")]
    evil = pytest_out(passed=1, failed=1)
    evil = type(evil)(1, EVIL, "", 0.1, False)
    srv = server(proj, fake, Runner(RED, RED, evil))  # the red test, the baseline, the check
    with client(srv) as c, tab(c) as (ws, _):
        seen: list[dict] = []
        action(ws, "run", {"plan": "mathx"}, seen=seen)
    raw = json.dumps(seen)
    assert "\\u001b" not in raw and "\\u0007" not in raw, "no escape sequence or control character reaches the page"
    for m in seen:
        assert "<img" not in (m.get("html") or ""), f"run text inside HTML: {m['type']}"
    it = [m["data"] for m in any_of(seen, "run_progress") if m["kind"] == "iteration"][-1]
    assert "FAILED test_x <img src=x onerror=alert(1)>" in it["output"], "kept as text, for textContent"


# B2: Run, Resume, Stop, and the server's refusals ---------------------------------------------------------

def test_the_server_refuses_what_the_command_layer_would(proj, fake) -> None:
    """Break 5 target: Resume on a failed run never reaches /run; nor Run on a plan that has a run, nor Resume
    with nothing to resume."""
    make_plan(proj, task("t1", max_iterations=1))
    fake.responses += [*turn(done="tried")]
    failed = runner_for(proj, fake, UI(), Runner(RED, RED, RED)).run("mathx")
    assert (failed.status, failed.stop_reason) == ("failed", "needs_revision")
    second_plan(proj, "fresh")
    reg, calls = spy_registry()
    srv = server(proj, fake, Runner(), registry=reg)
    with client(srv) as c, tab(c) as (ws, _):
        resume = action(ws, "resume", {"plan": "mathx"}, aid="a1")
        rerun = action(ws, "run", {"plan": "mathx"}, aid="a2")
        nothing = action(ws, "resume", {"plan": "fresh"}, aid="a3")
        bad = action(ws, "run", {"plan": "../etc"}, aid="a4")
        runs = c.get("/api/runs", headers=BEARER).json()
    assert not any(x["ok"] for x in (resume, rerun, nothing, bad))
    assert "isn't resumable" in text_of([{"type": "notice", "html": resume["html"]}])
    assert "stopped with a failure" in text_of([{"type": "notice", "html": rerun["html"]}])
    assert "nothing to resume" in text_of([{"type": "notice", "html": nothing["html"]}])
    assert calls == [], "no command ran"
    (card,) = [r for r in runs["runs"] if r["plan"] == "mathx-v1"]
    assert card["failed"] and not card["resumable"]
    assert [p["plan"] for p in runs["ready"]] == ["fresh-v1"] and runs["ready"][0]["run_blocked"] is None


def test_the_ui_wont_start_a_run_while_another_process_holds_the_lock(proj, fake) -> None:
    """Break 9 target: one /run at a time per project, across processes."""
    a = make_plan(proj, task("t1"))
    second_plan(proj, "second")
    held = planruns.create(plan_change_id=a.id, project="alpha", slug="mathx", version=1, branch="agent/plan-mathx-v1",
                           worktree_path=str(proj.root / "wt-x"), wt_slug="plan-mathx-v1", task_rows=[("t1", "task t1")])
    reg, calls = spy_registry()
    srv = server(proj, fake, Runner(), registry=reg)
    with planruns.claim("alpha", held.id):  # the REPL's /run, holding the lock
        with client(srv) as c, tab(c) as (ws, _):
            done = action(ws, "run", {"plan": "second"})
            runs = c.get("/api/runs", headers=BEARER).json()
    assert done["ok"] is False and "running in another process" in text_of([{"type": "notice", "html": done["html"]}])
    assert calls == [] and fake.requests == []
    assert [r["elsewhere"] for r in runs["runs"]] == [True], "shown as running elsewhere, state only"
    assert "running in another process" in runs["ready"][0]["run_blocked"]


def test_a_stopped_run_is_still_metered(proj, fake) -> None:
    """Break 6 target: Stop mid-stream ends the run as interrupted, after metering what streamed; it resumes."""
    make_plan(proj, task("t1", max_iterations=2))
    srv = server(proj, fake, Runner(RED, RED))  # the red test and the baseline; the call is stopped mid-stream
    first = [chunk({"role": "assistant", "content": ""}), chunk({"reasoning_content": "Thinking hard. " * 30}),
             chunk({"content": "Let me look at the tests first, "})]
    rest = [chunk({"content": "then fix it."}), chunk({"content": ""}, "stop", usage())]
    fake.responses.append(lambda request: httpx2.Response(200, headers={"content-type": "text/event-stream"},
                                                          stream=Gated(first, rest, srv.ui.cancelled.is_set)))
    with client(srv) as c, tab(c) as (ws, _):
        seen: list[dict] = []
        ws.send_json({"v": 1, "type": "action", "id": "r1", "name": "run", "args": {"plan": "mathx"}})
        until(ws, lambda m: m["type"] == "meter" and m["approx"] and m["output_tokens"] > 100, timeout=30, seen=seen)
        ws.send_json({"v": 1, "type": "cancel"})  # the live view's Stop
        until(ws, lambda m: m["type"] == "action_done", timeout=30, seen=seen)
        runs = c.get("/api/runs", headers=BEARER).json()
    t1 = planruns.tasks(planruns.latest("alpha").id)[0]
    rows = [r for r in ledger.rows() if r["run_id"] == t1.run_id]
    assert rows, "the stopped call's ledger row is missing"
    assert rows[0]["estimated"] == 1 and rows[0]["cost_usd"] > 0 and rows[0]["completion"] > 0
    assert (t1.status, t1.stop_reason) == ("stopped", "interrupted")
    assert runs["runs"][0]["resumable"] and runs["runs"][0]["resume_blocked"] is None


def test_stop_ends_the_command_an_agent_is_running(proj, fake) -> None:
    """Commit 18a: Stop doesn't wait for the test run. Its event ends as failed, with "stopped"."""
    make_plan(proj, task("t1", max_iterations=2))
    running = threading.Event()

    def runner(session, argv, wt):
        with activity.action(session, "run", "command", " ".join(argv)):
            if "--collect-only" in argv:
                return RED
            running.set()
            spawn(["/bin/sleep", "20"], cwd=Path("/"), env={}, timeout_s=30, limits=None)

    srv = server(proj, fake, runner)
    with client(srv) as c, tab(c) as (ws, _):
        seen: list[dict] = []
        ws.send_json({"v": 1, "type": "action", "id": "r1", "name": "run", "args": {"plan": "mathx"}})
        assert running.wait(20)
        pressed = time.monotonic()
        ws.send_json({"v": 1, "type": "cancel"})
        until(ws, lambda m: m["type"] == "action_done", timeout=15, seen=seen)
        assert time.monotonic() - pressed < 3
    run = planruns.latest("alpha")
    assert (run.status, run.stop_reason) == ("stopped", "interrupted")
    (start, end, said), *_ = activity.transcript("alpha", "backend")["actions"]
    assert end["outcome"] == "failed" and ("tool", "stopped") in said
    assert activity.open_spans("alpha") == []


# B1, B4: other processes, and runs from the REPL ----------------------------------------------------------

def test_runs_from_other_processes_reach_the_panel(proj, fake) -> None:
    """Break 8 target: a task advanced by another connection (the REPL's run) reaches the panel."""
    a = make_plan(proj, task("t1"))
    run = planruns.create(plan_change_id=a.id, project="alpha", slug="mathx", version=1, branch="agent/plan-mathx-v1",
                          worktree_path=str(proj.root / "wt-x"), wt_slug="plan-mathx-v1", task_rows=[("t1", "task t1")])
    srv = server(proj, fake, Runner(), watch_interval=0.05)
    with client(srv) as c, tab(c) as (ws, _):
        time.sleep(0.3)  # the watcher's first look
        planruns.set_task(run.id, "t1", iterations=1, cost_usd=0.01)  # only plan_tasks changes
        assert until(ws, "runs_changed", timeout=5)["project"] == "alpha"


# C: worktrees ---------------------------------------------------------------------------------------------

def test_merging_an_unfinished_run_asks_in_a_panel_with_its_tasks(proj, fake) -> None:
    run = _stopped_with_a_commit(proj, fake)
    before = head(proj.alpha_repo)
    reg, calls = spy_registry()
    srv = server(proj, fake, Runner(), registry=reg)
    with client(srv) as c, tab(c) as (ws, _):
        listed = {w["slug"]: w for w in c.get("/api/worktrees", headers=BEARER).json()["worktrees"]}
        w = listed[run.wt_slug]
        assert (w["branch"], w["merged"], w["needs_force"], w["run"]["status"]) == (run.branch, False, True, "stopped")
        assert w["ahead"] >= 1 and isinstance(w["behind"], int)
        seen: list[dict] = []
        ws.send_json({"v": 1, "type": "action", "id": "m1", "name": "wt_merge", "args": {"slug": run.wt_slug}})
        asked = confirm_after(ws, seen)
        merge = [m["data"] for m in any_of(seen, "run_progress") if m["kind"] == "merge"][-1]
        assert (asked["panel"], asked["choices"]) == ("merge", ["y", "n"])
        assert any("t2 · task t2 · stopped (checkin) · not finished" in line for line in merge["lines"])
        ws.send_json({"v": 1, "type": "confirm_response", "id": asked["id"], "answer": "y"})
        done = until(ws, lambda m: m["type"] == "action_done" and m["id"] == "m1", timeout=30)
    after = head(proj.alpha_repo)
    assert calls == [("/wt", f"merge {run.wt_slug}")] and after != before
    assert done["ok"] and f"as {after[:7]}" in text_of([{"type": "notice", "html": done["html"]}])
    assert planruns.get(run.id).closed


def test_dropping_unmerged_work_needs_the_typed_branch_name(proj, fake) -> None:
    """Break 7 target: the server checks the typed name; the page's disabled button isn't the check."""
    run = _stopped_with_a_commit(proj, fake)
    reg, calls = spy_registry()
    srv = server(proj, fake, Runner(), registry=reg)
    with client(srv) as c, tab(c) as (ws, _):
        for n, args in enumerate([{"slug": run.wt_slug}, {"slug": run.wt_slug, "typed": "agent/plan-mathx"},
                                  {"slug": run.wt_slug, "typed": run.wt_slug}]):
            refused = action(ws, "wt_drop", args, aid=f"d{n}")
            assert refused["ok"] is False, args
        assert calls == [] and worktree.get("alpha", run.wt_slug)
        done = action(ws, "wt_drop", {"slug": run.wt_slug, "typed": run.branch}, aid="ok")
    assert done["ok"] and calls == [("/wt", f"drop {run.wt_slug} --force")]
    assert run.wt_slug not in worktree.records("alpha")


def test_dropping_a_merged_worktree_needs_no_name(proj, fake) -> None:
    from daedalus.core.state import load_session

    session = load_session(proj.registry_path, proj.root / "state.json") if (proj.root / "state.json").exists() \
        else None
    srv = server(proj, fake, Runner())
    rec = worktree.create(srv.app.session, "tidy").record
    reg, calls = spy_registry()
    srv.registry = reg
    with client(srv) as c, tab(c) as (ws, _):
        w = {x["slug"]: x for x in c.get("/api/worktrees", headers=BEARER).json()["worktrees"]}["tidy"]
        assert (w["merged"], w["needs_force"]) == (True, False)
        done = action(ws, "wt_drop", {"slug": "tidy"})
    assert done["ok"] and calls == [("/wt", "drop tidy")] and "tidy" not in worktree.records("alpha")
    assert session is None or session.active == "alpha"
    assert not git(proj.alpha_repo, "branch", "--list", rec.branch).strip()


def test_the_repl_force_path_is_unchanged(proj, fake) -> None:
    """/wt drop without --force still refuses unmerged work with the same words, and --force still drops it."""
    from test_run_integrity import drive, repl_for

    run = _stopped_with_a_commit(proj, fake)
    repl, buf = repl_for(proj, fake)
    drive(repl, f"/wt drop {run.wt_slug}")
    assert (f"error: {run.branch} has 2 commit(s) not merged into HEAD; /wt merge {run.wt_slug} first, or "
            f"/wt drop {run.wt_slug} --force to throw them away") in buf.getvalue()
    assert run.wt_slug in worktree.records("alpha")
    repl, buf = repl_for(proj, fake)
    drive(repl, f"/wt drop {run.wt_slug} --force")
    assert f"dropped {run.worktree_path} and {run.branch}" in buf.getvalue()
    assert run.wt_slug not in worktree.records("alpha")


def test_the_worktree_diff_is_cleaned_split_by_file_and_capped(proj, fake) -> None:
    run = _stopped_with_a_commit(proj, fake)
    srv = server(proj, fake, Runner())
    with client(srv) as c:
        d = c.get(f"/api/wt_diff?slug={run.wt_slug}", headers=BEARER).json()
        assert c.get(f"/api/wt_diff?slug={run.wt_slug}").status_code == 401
        assert c.get("/api/wt_diff?slug=../../x", headers=BEARER).status_code == 404
    paths = [f["path"] for f in d["files"]]
    assert "src/x.py" in paths and not d["cut"]
    x = d["files"][paths.index("src/x.py")]
    assert {"kind": "add", "text": "+X = 1"} in x["lines"] and x["lines"][0]["kind"] == "meta"
    big = "".join(f"diff --git a/f{i}.py b/f{i}.py\n@@ -0,0 +1 @@\n+{'y' * 1000}\n" for i in range(300))
    capped = panels.diff_files(big + "diff --git a/z.py b/z.py\n+\x1b[31mred\n")
    assert capped["cut"] and capped["chars"] <= panels.DIFF_CAP
    assert capped["left_out"][-1] == "z.py" and len(capped["files"]) + len(capped["left_out"]) == 301


def test_the_repl_check_in_keeps_brackets_in_the_agents_summary(proj, fake) -> None:
    """Found in 14c's demo: the check-in's "last:" line went through rich markup and lost "[tool.ruff]"."""
    from test_run_integrity import drive, repl_for

    make_plan(proj, task("t1", max_iterations=2))
    fake.responses += [*turn(CONFTEST, done="set [tool.ruff] line-length = 100")]
    repl, buf = repl_for(proj, fake, Runner(RED, RED, RED))
    drive(repl, "/run mathx", "s")
    assert "last: set [tool.ruff] line-length = 100" in buf.getvalue()
