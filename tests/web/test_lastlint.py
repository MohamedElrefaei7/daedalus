"""Commit 23.0: lint on a plan's finished code. A test that imports a module nobody has written yet passes lint; once the module is
there, the same unchanged test doesn't (checked with the real Ruff 0.17.8), and nobody looked again."""

from __future__ import annotations

from pathlib import Path

import pytest
from core_conftest import git_commit_all
from parallel import Truth, writes
from test_loop import proj, turn  # noqa: F401  (proj is a fixture)
from test_parallel import show, two  # noqa: F401  (two is a fixture)
from test_planrun import make_plan, task
from test_several import several

from daedalus.app import waiting
from daedalus.core import planruns, worktree
from daedalus.sandbox import venv
from daedalus.sandbox.runner import RunResult
from daedalus.terminal import loop, planrun

TEST = 'def test_c():\n    assert src("c").C == 1'
UNSORTED = f"# UNSORTED\n{TEST}"


class Linted(Truth):
    """Ruff's import order, as it is here: a test marked UNSORTED is wrong only once the module it imports is there."""

    def __call__(self, session, argv, wt, **kw) -> RunResult:
        if argv[0] != "ruff":
            return super().__call__(session, argv, wt, **kw)
        bad = [f for f in argv if f.endswith(".py") and "# UNSORTED" in (Path(wt) / f).read_text() and (Path(wt) / "src/c.py").exists()]
        return RunResult(1 if bad else 0, "".join(f"{f}:1:1: I001 [*] Import block is un-sorted or un-formatted\n" for f in bad), "", 0.1, False)


@pytest.fixture
def planned(two):  # noqa: F811
    """The tests agent writes the failing test, then backend the module it imports."""
    (two.alpha_repo / "daedalus.toml").write_text('[sandbox]\nallow = ["pytest", "ruff"]\nlint = "ruff check"\n')
    for name in "ab":  # its two failing tests aren't this plan's to fix
        (two.alpha_repo / f"src/{name}.py").write_text(f"{name.upper()} = 0\n")
    git_commit_all(two.alpha_repo)
    ruff = venv.venv_path("alpha", two.alpha_repo) / "bin" / "ruff"
    ruff.write_text("#!/bin/sh\n")
    ruff.chmod(0o755)
    own = {"red_test": ["tests/test_c.py::test_c"], "done_when": "pytest -q tests/test_c.py"}
    make_plan(two, task("t1", agent="tests", goal="red", files=["tests/test_c.py"], after=[], **own),
              task("t2", files=["src/c.py"], after=["t1"], protected=["tests/test_c.py"], **own))
    return two


def go(w, *fix, runner=None):
    srv, fake = several(w, {"t1": turn(*writes(test_c=UNSORTED)), "t2": turn(*writes(c="C = 1")), "lint": [r for f in fix for r in f]},
                        runner or Linted())
    srv.app.run_plan("mathx")
    run = planruns.latest("alpha")
    assert run.status == "done", (run.stop_text, [t.text for t in planruns.tasks(run.id)])
    (item,) = [i for i in waiting.listed(srv.app.session) if i["kind"] == "merge"]
    return srv, fake, run, item


def test_what_a_new_module_brings_out_goes_back_to_the_agent_whose_file_it_is(planned) -> None:
    """Break 23.0/4 target."""
    _srv, fake, run, item = go(planned, turn(*writes(test_c=TEST)))
    assert "UNSORTED" not in show(planned, run, "tests/test_c.py"), "the import-order error would reach main"
    assert "tests/test_c.py:1: I001" in fake.said_to("lint") and "change nothing else" in fake.said_to("lint")
    assert "Lint on the finished code: nothing the plan added, after 1 error went back to be fixed" in item["facts"]
    (state,) = [s for s in loop.all_runs("alpha") if s["goal"] == "fix"]
    assert (state["agent"], state["files"]) == ("tests", ["tests/test_c.py"]), "it went to an agent that doesn't own the file"
    assert not [s for s in worktree.records("alpha") if "lint" in s], "its copy was left"


def test_whats_left_is_beside_merge_and_never_stops_the_plan(planned) -> None:
    """Break 23.0/4 target: both tries come to nothing."""
    _srv, _fake, run, item = go(planned, turn(), turn())
    left = next(f for f in item["facts"] if "Lint still finds" in f)
    assert "1 error the plan added" in left and "tests/test_c.py:1: I001" in left and {"ok": False, "text": "1 code style error left, listed under More detail"} in item["checks"]
    assert "UNSORTED" in show(planned, run, "tests/test_c.py") and [b["name"] for b in item["buttons"]] == ["wt_merge"]


def test_a_fix_that_checks_less_never_joins_the_plan(planned) -> None:
    empty = turn(*writes(test_c="def test_c():\n    pass"))
    _srv, _fake, run, item = go(planned, empty, empty)
    assert "assert" in show(planned, run, "tests/test_c.py") and any("Lint still finds" in f for f in item["facts"])


def test_with_nothing_left_nobody_is_asked_and_it_says_it_was_checked(planned) -> None:
    class Clean(Linted):
        def __call__(self, session, argv, wt, **kw):
            return RunResult(0, "", "", 0.1, False) if argv[0] == "ruff" else super().__call__(session, argv, wt, **kw)

    _srv, fake, _run, item = go(planned, runner=Clean())
    assert "Lint on the finished code: nothing the plan added" in item["facts"] and not fake.said_to("lint")


def test_a_linter_that_cant_run_at_the_end_is_said_and_not_called_clean(planned, monkeypatch) -> None:
    monkeypatch.setattr(planrun.lastlint, "look", lambda *a, **k: planrun.lastlint.Left((), "it timed out"))
    _srv, _fake, _run, item = go(planned)
    assert "Lint couldn't check the finished code: it timed out" in item["facts"] and {"ok": False, "text": "The code style couldn't be checked"} in item["checks"] and not any("nothing the plan added" in f for f in item["facts"])
