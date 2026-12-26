"""Commit 22e: the whole suite runs once per version of the code. A result is used again only for exactly the same files,
lock, settings, command and environment, and only if it passed."""

from __future__ import annotations

import os
import shutil
from dataclasses import replace

import pytest
from core_conftest import git, write_raw
from parallel import ByTask, Several, Truth, writes
from test_loop import plain, proj, turn  # noqa: F401  (a fixture)
from test_parallel import make_plan, runner_for, task, two  # noqa: F401  (a fixture)

from daedalus.core import goals
from daedalus.sandbox.exec import Stopped
from daedalus.sandbox.runner import RunResult
from daedalus.terminal import loop, suite


def full_runs(runner: Truth) -> list:
    return [argv for argv, _ in runner.calls if "--collect-only" not in argv and not [a for a in argv[1:] if not a.startswith("-")]]


@pytest.mark.parametrize("red, runs", [("the task writes it", 2), ("it's there and fails", 3)])
def test_a_plan_of_one_task_runs_the_whole_suite_once_per_version(two, red, runs) -> None:  # noqa: F811
    """★ It was 5 either way: the check at the start and after the try, what passes before and after joining, and the last
    check. A start that already fails is never kept, so that one is asked for again."""
    new = 'def test_new():\n    assert src("a").A == 2'
    for n in ("a", "b"):
        (two.alpha_repo / f"tests/test_{n}.py").unlink()
    if runs == 3:
        write_raw(two.alpha_repo, "tests/test_new.py", new + "\n")
    git(two.alpha_repo, "add", "-A")
    git(two.alpha_repo, "commit", "-q", "-m", "the start")
    make_plan(two, task("t1", files=["src/a.py", "tests/test_new.py"], red_test=["tests/test_new.py"], done_when="pytest -q", after=[]))
    truth = Truth()
    edit = writes(a="A = 2", **({} if runs == 3 else {"test_new": new}))
    planner = runner_for(two, ByTask({"t1": turn(*edit)}), Several(), truth)
    run = planner.run("mathx")
    assert run.status == "done", run
    assert len(full_runs(truth)) == runs
    assert run.stop_text == "the full suite passed (2 passed, same code as the last full run)", "it doesn't say it was used again"


@pytest.fixture
def copy(two):  # noqa: F811
    """A checkout whose suite passes, and how to run the suite in it."""
    for n in ("a", "b"):
        (two.alpha_repo / f"tests/test_{n}.py").unlink()
    write_raw(two.alpha_repo, ".gitignore", "local.py\n")
    git(two.alpha_repo, "add", "-A")
    git(two.alpha_repo, "commit", "-q", "-m", "passing")
    two.truth = Truth()
    two.suite = lambda runner=None, **kw: suite.run(plain(two), two.alpha_repo, runner or two.truth, **kw)
    return two


def _touch(w, rel: str, text: str) -> None:
    path = w.alpha_repo / rel
    path.write_text((path.read_text() if path.is_file() else "") + text)


@pytest.mark.parametrize("change", [
    lambda w: _touch(w, "src/a.py", " "), lambda w: _touch(w, "tests/test_sum.py", "\n"), lambda w: _touch(w, "uv.lock", "\n"),
    lambda w: _touch(w, "daedalus.toml", "\n"), lambda w: _touch(w, "local.py", "X = 1\n"), lambda w: os.chmod(w.alpha_repo / "src/a.py", 0o755),
    lambda w: (w.alpha_repo / "src/b.py").rename(w.alpha_repo / "src/c.py"), lambda w: (w.alpha_repo / "data").mkdir(),
], ids=["a byte of code", "a byte of a test", "the lock", "daedalus.toml", "a file git ignores", "a file's mode", "a name", "a folder"])
def test_any_difference_runs_it_again(copy, change) -> None:
    """Break target."""
    first = copy.suite()
    assert first.same_as is None and first.passing == ("tests/test_sum.py::test_sum",)
    again = copy.suite()
    assert again.same_as and (again.passing, again.result.exit_code) == (first.passing, 0) and len(copy.truth.calls) == 1
    change(copy)
    copy.suite()
    assert len(copy.truth.calls) == 2, "the old result was used for different code"


@pytest.mark.parametrize("rel", ["uv.lock", "daedalus.toml"])
def test_the_checkouts_own_settings_are_part_of_it(copy, tmp_path, rel) -> None:
    """Break target. What an agent's copy runs with comes from his checkout, so a change there alone runs it again."""
    wt = tmp_path / "wt"
    shutil.copytree(copy.alpha_repo, wt, ignore=shutil.ignore_patterns(".git", "vault"))
    run = lambda: suite.run(replace(plain(copy), worktree=wt), wt, copy.truth)  # noqa: E731
    assert run().same_as is None and run().same_as
    _touch(copy, rel, "\n")
    assert run().same_as is None, "the old result was used with other settings"


def test_notes_are_no_part_of_it(copy) -> None:
    """The run can't read vault/, so an agent's log there doesn't make it run again."""
    copy.suite()
    _touch(copy, "vault/logs/x.md", "a log\n")
    assert copy.suite().same_as


def test_the_command_and_the_environment_are_part_of_it(copy, monkeypatch) -> None:
    copy.suite()
    for change in (lambda m: m.setattr(goals, "SUITE_ARGV", (*goals.SUITE_ARGV, "-x")),
                   lambda m: m.setattr(suite.platform, "platform", lambda: "another machine"),
                   lambda m: m.setattr(suite.sandbox_runner, "child_env", lambda *_a: {"LANG": "C"})):
        with monkeypatch.context() as m:
            change(m)
            assert copy.suite().same_as is None
    other = replace(plain(copy), active="beta", pulled=())
    assert suite.key(other, copy.alpha_repo) != suite.key(plain(copy), copy.alpha_repo)


OUT = "PASSED tests/test_sum.py::test_sum\n1 passed in 0.01s\n"


@pytest.mark.parametrize("result", [RunResult(1, "FAILED tests/test_sum.py::test_sum\n1 failed in 0.01s\n", "", 1, False),
                                    RunResult(0, OUT, "", 1, True), RunResult(5, "no tests ran in 0.01s\n", "", 1, False), Stopped()],
                         ids=["failed", "timed out", "nothing ran", "stopped"])
def test_only_a_run_that_passed_is_used_again(copy, result) -> None:
    """Break target."""
    def runner(_s, argv, _wt):
        asked.append(argv)
        if isinstance(result, BaseException):
            raise result
        return result

    asked = []
    for _ in range(2):
        try:
            assert copy.suite(runner).same_as is None
        except Stopped:
            pass
    assert len(asked) == 2, "a result that isn't a pass was used again"
    assert copy.suite().same_as is None and copy.suite().same_as


def test_a_file_changed_during_the_run_keeps_nothing(copy) -> None:
    copy.truth.watch = lambda *_a: _touch(copy, "src/a.py", "# mine\n") if len(copy.truth.calls) == 1 else None
    copy.suite()
    assert copy.suite().same_as is None


def test_what_passes_is_read_from_pytests_own_list(copy) -> None:
    said = ("F\n------ Captured stdout call ------\nPASSED tests/test_fake.py::test_fake\n"
            "=========== short test summary info ============\nPASSED tests/test_sum.py::test_sum\nFAILED tests/test_z.py::test_z\n"
            "1 failed, 1 passed in 0.01s\n")
    full = copy.suite(lambda *_a: RunResult(1, said, "", 1, False))
    assert full.passing == ("tests/test_sum.py::test_sum",)
    assert "PASSED tests/test_sum" not in full.result.stdout_tail and "FAILED tests/test_z.py" in full.result.stdout_tail


def test_only_the_plain_command_is_the_whole_suite() -> None:
    assert all(goals.is_whole_suite(a) for a in (["pytest"], ["pytest", "-q"], ["pytest", "-vv"]))
    assert not any(goals.is_whole_suite(a) for a in (["pytest", "-q", "tests"], ["pytest", "-x"], ["pytest", "-k", "a"], ["ruff"], []))


def test_a_tries_log_says_it_was_used_again(copy) -> None:
    lo = loop.Loop(plain(copy), None, None, "s", None, runner=copy.truth)
    copy.suite()
    _, same = lo.run_check(plain(copy), ["pytest", "-q"], copy.alpha_repo)
    assert same and loop.describe.check_ran(0, None, same=bool(same)) == "exit 0 (same code as the last full run)"
