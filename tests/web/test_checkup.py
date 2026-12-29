"""Commit 22e: what a plan needs from the project is said before it runs, and is never the plan's fault."""

from __future__ import annotations

import subprocess
from types import SimpleNamespace

import pytest
from core_conftest import git, git_commit_all, head, own, write_raw
from test_loop import UI, Runner, plain, proj, pytest_out, turn  # noqa: F401  (proj is a fixture)
from test_planrun import RED, make_plan, runner_for, statuses, task
from test_several import BEARER
from web_helpers import agents_when, action, client, idle_after_job, make_server, tab, text_of, until

from daedalus.app import acts, describe, planpage
from daedalus.core import planruns, plans, roles, worktree
from daedalus.core.errors import CommitFailed
from daedalus.core.planruns import RunError
from daedalus.sandbox import venv
from daedalus.sandbox.errors import SandboxUnavailable
from daedalus.sandbox.runner import RunResult
from daedalus.terminal import checkup

FIX = ("write_code", {"rel_path": "tests/test_x.py", "content": "def test_x():\n    pass\n"})


@pytest.fixture(autouse=True)
def set_up(monkeypatch):
    """The real checkup, on a fake uv: ``uv.said`` is what `uv lock --check` answers, ``uv.calls`` what was run."""
    uv = SimpleNamespace(code=0, said="", calls=[])

    def run(argv, repo):
        uv.calls.append(argv)
        if argv == ["uv", "lock"] and uv.code == 0:
            (repo / "uv.lock").write_text("version = 2\n")
        return SimpleNamespace(exit_code=uv.code, stderr_tail=uv.said, stdout_tail="", timed_out=False)

    monkeypatch.setattr(checkup, "_uv", run)
    monkeypatch.setattr(checkup, "_kept", {})
    monkeypatch.setattr(checkup, "_asked", {})
    return uv


@pytest.fixture
def ready(proj):  # noqa: F811
    """A project with nothing wrong with it."""
    write_raw(proj.alpha_repo, "pyproject.toml", '[project]\nname = "alpha"\nversion = "0"\n')
    write_raw(proj.alpha_repo, "src/a.py", "A = 1\n")
    git_commit_all(proj.alpha_repo)
    own(proj, "backend", ["src/**", "tests/**", "pyproject.toml"])
    return proj


def by_key(found: checkup.Found) -> dict[str, checkup.Item]:
    return {i.key: i for i in reversed(found.items)}


def look(w, runner=None) -> checkup.Found:
    return checkup.look(plain(w), runner or Runner())


# The list ------------------------------------------------------------------------------------------------------------

def test_a_project_thats_ready_has_nothing_to_look_at(ready) -> None:
    before = checkup.known(plain(ready))
    assert {i.key for i in before.items if i.state == checkup.UNKNOWN} == {"lock", "tests"}, "it says what it hasn't checked"
    found = look(ready)
    assert not found.blocking() and not found.to_look_at() and by_key(found)["tests"].text == "pytest finds the tests (2)"
    assert [i.key for i in found.items][:4] == ["git", "vault", "lock", "commands"]
    assert checkup.known(plain(ready)) == found, "what was asked is remembered"


def _gone(name):
    def make(w):
        (w.alpha_repo / name).unlink()
        git_commit_all(w.alpha_repo)
    return make


def _write(name, text, commit=True):
    def make(w):
        write_raw(w.alpha_repo, name, text)
        if commit:
            git(w.alpha_repo, "add", "-f", name)
            git(w.alpha_repo, "commit", "-q", "-m", name)
    return make


def _no_pytest(w):
    (venv.venv_path("alpha", w.alpha_repo) / "bin/pytest").unlink()


def _pause_all(w):
    for slug in ("backend", "tests"):
        note = w.alpha / f"agents/{slug}.md"
        note.write_text(note.read_text().replace("status: active", "status: paused"))


@pytest.mark.parametrize("make, key, said, do", [
    (_write(".gitignore", "vault/\n"), "vault", "git ignores vault/", ""),
    (_gone("pyproject.toml"), "lock", "no pyproject.toml", ""),
    (_gone("uv.lock"), "lock", "no uv.lock", "lock"),
    (_write("uv.lock", "version = 9\n", commit=False), "lock", "isn't saved in git", "lock"),
    (_write(".gitignore", "uv.lock\n"), "lock", "git ignores uv.lock", ""),
    (_gone("daedalus.toml"), "commands", "no daedalus.toml", "commands"),
    (_write("daedalus.toml", '[sandbox]\nallow = ["ruff"]\n'), "commands", "doesn't let agents run pytest", ""),
    (_write("daedalus.toml", "[sandbox\n"), "commands", "not valid TOML", ""),
    (_no_pytest, "commands", "pytest isn't installed", ""),
    (_write("daedalus.toml", '[sandbox]\nallow = ["pytest", "ruff"]\nlint = "ruff check"\n'), "lint", "ruff should look for small problems in the code, but it isn't installed", ""),
    (_write("pytest.ini", "[pytest]\ntestpaths = tests vault\n"), "testpaths", "takes in vault/", ""),
    (_pause_all, "roles", "No agent can take work", ""),
], ids=["vault ignored", "no pyproject", "no lock", "lock uncommitted", "lock ignored", "no toml", "no pytest allowed", "bad toml",
        "pytest not installed", "linter not installed", "testpaths", "no agents"])
def test_each_problem_is_named_with_what_to_do_about_it(ready, make, key, said, do) -> None:
    make(ready)
    found = look(ready)
    item = next(i for i in found.blocking() if i.key == key)
    assert said in item.text and item.how and item.do == do


def test_an_old_lock_and_tests_that_cant_be_collected_are_problems(ready, set_up) -> None:
    set_up.code, set_up.said = 1, "error: The lockfile at `uv.lock` needs to be updated, but `--check` was provided."
    assert (i := by_key(look(ready))["lock"]).state == checkup.PROBLEM and i.do == "lock"
    write_raw(ready.alpha_repo, "src/b.py", "B = 1\n")
    git_commit_all(ready.alpha_repo)
    set_up.code, set_up.said = 2, "error: no network"
    broken = RunResult(2, "\n==== ERRORS ====\nE   ModuleNotFoundError: No module named 'x'\nERROR tests/test_x.py\n1 error in 0.01s\n", "", 0.1, False)
    found = look(ready, Runner(collects=[broken]))
    assert by_key(found)["lock"].state == checkup.UNKNOWN and "no network" in by_key(found)["lock"].text, "not checked is said, never guessed"
    (item,) = found.blocking()
    assert item.files == ("tests/test_x.py",) and "No module named 'x'" in item.how
    assert not found.blocking(["tests/test_x.py"]), "a red test that can't be imported yet is what the plan is for"


def test_looking_again_runs_nothing_until_something_changes(ready, set_up, monkeypatch) -> None:
    runner = Runner()
    look(ready, runner)
    started, real = [], subprocess.Popen.__init__
    monkeypatch.setattr(subprocess.Popen, "__init__", lambda self, *a, **k: (started.append(a or k), real(self, *a, **k))[1])
    look(ready, runner)
    checkup.known(plain(ready))
    assert not started and len(set_up.calls) == 1 and len(runner.collect_calls) == 1
    write_raw(ready.alpha, "concepts/new.md", "x\n")
    git_commit_all(ready.alpha_repo)
    look(ready, runner)
    assert len(runner.collect_calls) == 1, "a note isn't code, so the tests weren't listed again"
    write_raw(ready.alpha_repo, "src/a.py", "A = 2\n")
    git_commit_all(ready.alpha_repo)
    assert by_key(checkup.known(plain(ready)))["tests"].state == checkup.UNKNOWN, "an answer about other code"
    look(ready, runner)
    assert len(runner.collect_calls) == 2


# Never the plan's fault ------------------------------------------------------------------------------------------------

def test_a_plan_isnt_to_blame_for_the_setup(ready, fake) -> None:
    """Break 1 target."""
    make_plan(ready)
    _gone("uv.lock")(ready)
    page = planpage.detail(plain(ready), "mathx-v1")
    assert (page["status"], page["label"]) == ("setup", "Setup needed"), "a setup problem is blamed on the plan"
    assert "no uv.lock" in page["why"] and page["actions"]["run"]["blocked"] == describe.SETUP["first"]
    with pytest.raises(RunError, match=r"(?s)The plan is fine, and nothing was started\..*✗ There's no uv.lock"):
        runner_for(ready, fake, UI(), Runner()).run("mathx")
    assert not planruns.runs("alpha") and not worktree.records("alpha") and not fake.requests, "something was started"


@pytest.mark.parametrize("when", ["the red test", "its own check", "against the code before", "joining", "the last check"])
def test_a_setup_problem_while_it_runs_stops_it_and_it_goes_on(ready, fake, when) -> None:
    """Break 1 target, partway. ★ It never ends as "needs revision", and nothing done is done again."""
    make_plan(ready)
    good = [RED, RED, *[pytest_out(passed=2)] * (3 if when == "against the code before" else 2)]
    at = {"the red test": 0, "its own check": 2}.get(when, 3)
    runner = Runner(*good)

    def breaks(session, argv, wt, **kw):
        before = wt.name.startswith("cf-")
        if len(runner.calls) == at and "--collect-only" not in argv and runner.listing == (when == "joining") \
                and before == (when == "against the code before") and not getattr(breaks, "mended", False):
            raise SandboxUnavailable("sandbox unavailable")
        return runner(session, argv, wt, **kw)

    breaks.__wrapped__ = runner
    fake.responses += turn(FIX)
    run = runner_for(ready, fake, UI(), breaks).run("mathx")
    assert (run.status, run.stop_reason) == ("stopped", "setup"), "a setup problem is blamed on the plan"
    page = planpage.detail(plain(ready), "mathx-v1")
    assert page["status"] == "setup" and "sandbox unavailable" in page["why"] and page["actions"]["run"]["name"] == "resume"
    breaks.mended = True
    asked = len(fake.requests)
    run = runner_for(ready, fake, UI(), breaks).run("mathx")
    assert run.status == "done" and statuses(run.id) == [("t1", "done", None)]
    assert (len(fake.requests) == asked) == (when != "the red test"), "what was done was done again"


def test_approve_and_run_show_the_same_list(ready, fake) -> None:
    p = make_plan(ready, approve=False)
    srv = make_server(ready, fake)
    srv.app.runner = Runner()
    with client(srv) as c, tab(c) as (ws, _):
        page = lambda: c.get("/api/plan_page?plan=mathx-v1", headers=BEARER).json()  # noqa: E731
        first = page()["actions"]["setup"]
        assert action(ws, "checkup", {}, aid="c1")["ok"]
        waiting = page()["actions"]["setup"]
        assert first != waiting and all(r["state"] != "unknown" for r in waiting["rows"])
        assert action(ws, "approve", {"plan": p.id, "accept": True, "new_decisions": 1}, aid="a1")["ok"]
        now = page()
        assert now["actions"]["setup"] == waiting and "run" in now["actions"]
        assert c.get("/api/checkup", headers=BEARER).json()["rows"] == waiting["rows"], "the menu's list is another one"


# Do it ---------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name, what", [("uv.lock", "lock"), ("daedalus.toml", "commands")])
def test_do_it_commits_one_file_and_nothing_else(ready, fake, name, what) -> None:
    _gone(name)(ready)
    write_raw(ready.alpha_repo, "mine.txt", "x\n")
    git(ready.alpha_repo, "add", "mine.txt")
    srv = make_server(ready, fake)
    with client(srv) as c, tab(c) as (ws, _):
        c.get("/api/graph", headers=BEARER)
        agents_when(ws, lambda m: m["setup"] == "Setup (1)")
        done = action(ws, "setup", {"what": what})
        assert done["ok"] and f"{name} is there and saved" in text_of([{"type": "notice", "html": done["html"]}])
        assert not action(ws, "setup", {"what": "rm -rf"}, aid="a2")["ok"]
    assert git(ready.alpha_repo, "show", "--name-only", "--format=", "HEAD").split() == [name]
    assert all(r.active for r in roles.load(plain(ready))), "an agent's note says it runs something the new file doesn't allow"
    assert git(ready.alpha_repo, "diff", "--cached", "--name-only").split() == ["mine.txt"], "what he staged isn't as it was"


@pytest.mark.parametrize("name, what", [("uv.lock", "lock"), ("daedalus.toml", "commands")])
def test_do_it_that_fails_leaves_everything_as_it_was(ready, monkeypatch, name, what) -> None:
    _gone(name)(ready)
    write_raw(ready.alpha_repo, "mine.txt", "x\n")
    git(ready.alpha_repo, "add", "mine.txt")
    repo = ready.alpha_repo
    before = (git(repo, "status", "--porcelain"), git(repo, "ls-files", "-s"), head(repo))

    def no(r, rel, message, add):
        git(r, "add", "--", rel)
        raise CommitFailed("git commit failed", "a hook said no")

    monkeypatch.setattr(checkup, "commit_path", no)
    with pytest.raises(checkup.SetupError, match="a hook said no"):
        checkup.do(plain(ready), what)
    assert (git(repo, "status", "--porcelain"), git(repo, "ls-files", "-s"), head(repo)) == before


def test_deepseek_may_only_put_up_a_card_for_the_setup_and_never_for_owns() -> None:
    assert acts.ACTS["setup"].tier == "card" and acts.ACTS["project_needs"].tier == "free"
    assert "/owns" in acts.MOHAMEDS and not any("/owns" in a.commands for a in acts.ACTS.values())


# Roles ------------------------------------------------------------------------------------------------------------------------

def test_a_roles_files_are_proposed_from_the_folders_there_are(ready, fake) -> None:
    for old, new in (("src/a.py", "scratch/core/a.py"), ("tests/test_x.py", "checks/tests/test_x.py"), ("tests/test_y.py", "checks/tests/test_y.py")):
        (ready.alpha_repo / new).parent.mkdir(parents=True, exist_ok=True)
        git(ready.alpha_repo, "mv", old, new)
    write_raw(ready.alpha_repo, "docs/guide.md", "x\n")
    git_commit_all(ready.alpha_repo)
    own(ready, "backend", ["src/**"])
    better = {i.agent: i.better for i in checkup.known(plain(ready)).items if i.better}
    assert better == {"backend": ("scratch/**",), "tests": ("checks/tests/**",)}
    srv = make_server(ready, fake)
    with client(srv) as c, tab(c) as (ws, _):
        rows = {r["agent"]: r for r in c.get("/api/checkup", headers=BEARER).json()["rows"] if r["agent"]}
        assert rows["backend"]["owns"] == "scratch/**" and rows["backend"]["better"] and rows["backend"]["note"] == "agents/backend.md"
        assert action(ws, "owns", {"agent": "backend", "owns": "scratch/** tools/*.py"})["ok"]  # as he edited it
        for bad in ({"agent": "orchestrator", "owns": "**"}, {"agent": "backend", "owns": " "}, {"agent": "backend", "owns": "../x"}):
            assert not action(ws, "owns", bad, aid=f"b{bad['agent']}{len(bad['owns'])}")["ok"]
    assert roles.get(plain(ready), "backend").owns == ("scratch/**", "tools/*.py")
    assert not any(i.better for i in checkup.known(plain(ready)).items if i.agent == "backend")


def test_a_file_nobody_owns_names_the_role_to_change(ready) -> None:
    own(ready, "backend", ["src/**"])
    make_plan(ready, task(files=["src/a.py", "tests/test_x.py"]))
    fm = {"title": "Docs", "summary": "Docs.", "spec": "[[spec]]", "decisions": [], "tasks": [
        task(files=["docs/x.py", "tests/test_x.py"]), task("t2", files=["other/test_z.py", "tests/test_y.py"], red_test=["tests/test_y.py"])]}
    with pytest.raises(plans.PlanInvalid) as e:
        plans.submit(plain(ready), "claude", "docs", fm, "Why.", daily_cap=1.0)
    said = "\n".join(e.value.errors)
    assert "'docs/x.py' isn't backend's to write" in said and "add the file to its owns in agents/backend.md" in said
    assert "'other/test_z.py' isn't backend's" in said and "agents/tests.md" in said, "a test is the tests agent's to own"


def test_a_new_project_is_told_at_once_what_a_plan_will_need(ready, fake) -> None:
    repo = ready.alpha_repo.parent / "fresh"
    repo.mkdir()
    git(repo, "init", "-q")
    write_raw(repo, "app/main.py", "X = 1\n")
    git_commit_all(repo)
    srv = make_server(ready, fake)
    srv.app.runner = Runner()
    with client(srv) as c, tab(c) as (ws, _):
        ws.send_json({"v": 1, "type": "command", "line": f"/new fresh --repo {repo}"})
        said = text_of(idle_after_job(ws))
    assert describe.setup("heading") in said and "✗ There's no pyproject.toml" in said and "✗ There's no daedalus.toml" in said, said
    assert "/owns backend app/**" in said, "it doesn't propose who should write app/"
