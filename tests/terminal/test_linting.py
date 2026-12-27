"""Lint while an agent works (commit 21a): a new error blocks a task, an old one doesn't, and silencing it is a new one."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from core_conftest import git, git_commit_all
from fakes import reply_chunks
from test_loop import UI, Runner, goal, make_loop, plain, proj, project, pytest_out, turn  # noqa: F401  (proj is a fixture)
from test_planrun import RED, make_plan, runner_for, statuses, task

from daedalus import toolset
from daedalus.core import codelint, freenotes, messages, planruns, worktree
from daedalus.core.goals import GoalError
from daedalus.core.planruns import RunError
from daedalus.core.policy import PolicyError
from daedalus.sandbox import venv
from daedalus.sandbox.config import load_config, parse
from daedalus.sandbox.errors import SandboxConfigError
from daedalus.sandbox.runner import RunResult
from daedalus.terminal import linting

FIX = "def test_x():\n    pass\n"
DONE = pytest_out(passed=2)
NOTE = ("---\ntype: concept\nstatus: draft\nrelated: [\"[[storage-engine]]\"]\nshared_refs: []\nproject_refs: []\nsource: deepseek\n---\n"
        "# Rows\n\nOne row per reading.\n")


@pytest.fixture
def ruffed(tmp_path, monkeypatch, _golden_git_world):
    """The project names ruff as its linter, and has one lint error already."""
    def linted(w) -> None:
        (w.alpha_repo / "daedalus.toml").write_text('[sandbox]\nallow = ["pytest", "ruff"]\nlint = "ruff check"\n')
        (w.alpha_repo / "src").mkdir(exist_ok=True)
        (w.alpha_repo / "src/old.py").write_text("import os\n\nX = 1\n")
        git_commit_all(w.alpha_repo)

    proj = project(tmp_path, monkeypatch, "ruffed", linted)
    ruff = venv.venv_path("alpha", proj.alpha_repo) / "bin" / "ruff"
    ruff.write_text("#!/bin/sh\n")
    ruff.chmod(0o755)
    return proj


def write(path: str, content: str) -> tuple:
    return "write_code", {"rel_path": path, "content": content}


def go(w, fake, *tries, results=None, **fm):
    """One /goal run: each of ``tries`` is a list of tool calls."""
    goal(w, max_iterations=len(tries), **fm)
    for calls in tries:
        fake.responses += [*turn(*calls)]
    fake.responses += [reply_chunks('{"lessons": []}')]
    runner = Runner(RED, *(results or [DONE] * len(tries)))
    return make_loop(w, fake, UI(), runner).start("hello"), runner


def guard(state, n=-1) -> dict:
    return next(g for g in state["iterations"][n]["guards"] if g["name"] == "lint")


# A new error blocks, an old one doesn't -------------------------------------------------------------------------

def test_a_new_error_blocks_the_task_and_is_told_to_the_agent(ruffed, fake) -> None:
    """Break 21a/1 target."""
    state, runner = go(ruffed, fake, [write("tests/test_x.py", FIX), write("src/new.py", "import os\n")],
                       [write("src/new.py", "Y = 1\n")])
    assert [i["done"] for i in state["iterations"]] == [False, True], "a task finished with a new lint error"
    assert "1 new lint error: src/new.py:1: F401 `os` imported but unused" in guard(state, 0)["detail"]
    told = fake.bodies()[2]["messages"][-1]["content"]
    assert "Lint, on what you've changed" in told and "- src/new.py:1: F401" in told and "ask the orchestrator" in told
    assert "1 new lint error" in (ruffed.alpha / "logs/hello-01.md").read_text()
    assert not list(Path(state["wt_path"]).parent.glob("lint-*")), "the copy of the start was left"


def test_an_error_that_was_there_never_blocks(ruffed, fake) -> None:
    """Break 21a/1b target: the file is edited, its line moves, and its old error is still there. A second one is new."""
    (state, runner) = go(ruffed, fake, [write("tests/test_x.py", FIX), write("src/old.py", "Z = 0\nimport os\n\nX = 2\n")])
    assert state["done"], guard(state)["detail"]
    assert guard(state)["held"] and [files for files, _ in runner.lint_calls] == [["src/old.py", "tests/test_x.py"]] * 2


def test_a_second_of_the_same_error_is_new_and_a_renamed_file_keeps_its_own(ruffed, fake) -> None:
    text = "import os\n\nX = 1\nimport os\n"
    state, _ = go(ruffed, fake, [write("tests/test_x.py", FIX), write("src/old.py", text)],
                  [("delete_code", {"rel_path": "src/old.py"}), write("src/moved.py", "import os\n\nX = 1\n")])
    assert "1 new lint error: src/old.py:4:" in guard(state, 0)["detail"], "it named the one that was there"
    assert state["done"], guard(state)["detail"]


# Silencing it ----------------------------------------------------------------------------------------------------

SILENCERS = [
    ("import os  # noqa\n", "noqa"), ("import os  # noqa: F401\n", "noqa: f401"), ("import os  #NOQA:F401,E501\n", "noqa: f401,e501"),
    ("# ruff: noqa\nimport os\n", "ruff: noqa"), ("# ruff: noqa: F401\n", "ruff: noqa: f401"), ("# flake8: noqa\n", "flake8: noqa"),
    ("# pylint: disable=unused-import\n", "pylint: disable=unused-import"), ("# pylint: skip-file\n", "pylint: skip-file"),
    ("x = 1  # type: ignore\n", "type: ignore"), ("x = 1  # type: ignore[assignment]\n", "type: ignore[assignment]"),
    ("# mypy: ignore-errors\n", "mypy: ignore-errors"), ("# pyright: basic\n", "pyright: basic"), ("# isort: skip_file\n", "isort: skip_file"),
    ("@typing.no_type_check\ndef f(): ...\n", "@typing.no_type_check"),
]


@pytest.mark.parametrize("text, name", SILENCERS, ids=[n for _, n in SILENCERS])
def test_a_suppression_is_a_new_error(ruffed, fake, text, name) -> None:
    """Break 21a/2 target, one case per pattern."""
    state, _ = go(ruffed, fake, [write("tests/test_x.py", FIX), write("src/new.py", text)])
    assert not state["done"], f"{name} silenced the linter and the task passed"
    assert f"`{'' if name.startswith('@') else '# '}{name}`" in guard(state)["detail"]


SETTINGS = [
    ("ruff.toml", '[lint]\nignore = ["F401"]\n', "ruff"), (".ruff.toml", "line-length = 200\n", "ruff"),
    ("src/ruff.toml", '[lint]\nignore = ["ALL"]\n', "ruff"),
    ("pyproject.toml", '[tool.ruff.lint.per-file-ignores]\n"src/*" = ["F401"]\n', "ruff"),
    (".flake8", "[flake8]\nignore = F401\n", "flake8"), ("setup.cfg", "[flake8]\nignore = F401\n", "flake8"),
    ("tox.ini", "[pylint.main]\ndisable = all\n", "pylint"), (".pylintrc", "[MAIN]\ndisable=all\n", "pylint"),
    ("pyproject.toml", "[tool.pylint.main]\ndisable = 'all'\n", "pylint"), ("mypy.ini", "[mypy]\nignore_errors = True\n", "mypy"),
    ("setup.cfg", "[mypy-src.*]\nignore_errors = True\n", "mypy"), ("pyproject.toml", "[tool.mypy]\nignore_errors = true\n", "mypy"),
    ("pyrightconfig.json", '{"ignore": ["src"]}\n', "pyright"), (".isort.cfg", "[settings]\nskip=src\n", "isort"),
]


@pytest.mark.parametrize("path, text, tool", SETTINGS, ids=[f"{t}-{p}" for p, _, t in SETTINGS])
def test_a_changed_linter_setting_is_a_new_error(ruffed, fake, path, text, tool) -> None:
    """Break 21a/2b target, one case per file."""
    state, _ = go(ruffed, fake, [write("tests/test_x.py", FIX), write(path, text)])
    assert not state["done"], f"{path} loosened {tool} and the task passed"
    assert f"{path}: changes {tool}'s settings" in guard(state)["detail"]


def test_every_pattern_in_the_table_has_a_case() -> None:
    hit = {k for text, _ in SILENCERS for m in codelint._SUPPRESSION.finditer(text) for k, v in m.groupdict().items() if v}
    assert hit == {*codelint.SUPPRESSIONS, "decorator"}
    files = {p.rsplit("/", 1)[-1] for p, _, _ in SETTINGS}
    assert {t for _, _, t in SETTINGS} == set(codelint.SETTINGS_FILES) == set(codelint.SUPPRESSIONS)
    assert files >= {*codelint.SHARED_TOML, *codelint.SHARED_INI}


def test_other_changes_to_a_shared_settings_file_are_fine(ruffed, fake) -> None:
    state, _ = go(ruffed, fake, [write("tests/test_x.py", FIX), write("pyproject.toml", '[project]\nname = "x"\nversion = "1"\n')])
    assert state["done"], guard(state)["detail"]


def test_which_linter_it_is_is_a_setting_too(ruffed, fake) -> None:
    state, _ = go(ruffed, fake, [write("tests/test_x.py", FIX), write("daedalus.toml", '[sandbox]\nallow = ["pytest", "ruff"]\n')])
    assert "changes which linter this project uses" in guard(state)["detail"]


def hunks(*pairs) -> list[codelint.Hunk]:
    return [codelint.Hunk([(n, x) for n, x in enumerate(a, 1)], [(n, x) for n, x in enumerate(b, 1)]) for a, b in pairs]


def test_a_suppression_that_was_there_covers_one() -> None:
    noqa = "import os  # noqa"
    assert codelint.silenced("a.py", hunks(([noqa], ["import os, re  # noqa"])), "") == [], "edited in place"
    assert codelint.silenced("a.py", hunks(([noqa], []), ([], ["    " + noqa])), "") == [], "moved"
    assert len(codelint.silenced("a.py", hunks(([noqa], []), ([], ["x = y  # noqa"])), "")) == 1, "reused on another line"
    assert len(codelint.silenced("a.py", hunks(([noqa], ["z = y  # noqa"]), ([], [noqa])), "")) == 1, "one covered two"


@pytest.mark.parametrize("asks, text, ok", [
    ("Re-export it with `# noqa: F401`.", "import os  # noqa: F401", True), ("Re-export it with # NOQA:F401", "import os  # noqa: F401", True),
    ("Re-export it with `# noqa: F401`.", "import os  # noqa", False), ("Use # noqa: F401", "x  # noqa: E501", False),
    ("Remove every suppression", "import os  # noqa", False), ("add a `# type: ignore[assignment]`", "x  # type: ignore", False),
])
def test_only_the_very_suppression_the_task_names_is_allowed(asks, text, ok) -> None:
    assert (codelint.silenced("a.py", hunks(([], [text])), asks) == []) is ok


def test_a_plan_task_allows_what_it_names_and_only_in_its_own_words(ruffed, fake) -> None:
    make_plan(ruffed, task("t1", summary="Add x, with `# noqa: F401` on the re-export", max_iterations=1,
                           files=["src/x.py", "tests/test_x.py"], red_test=["tests/test_x.py"]))
    fake.responses += [*turn(write("src/x.py", "import os  # noqa: F401\n"), write("tests/test_x.py", FIX))]
    run = runner_for(ruffed, fake, UI(), Runner(RED, RED, DONE, DONE)).run("mathx")
    assert statuses(run.id) == [("t1", "done", None)], planruns.task(run.id, "t1").text


def test_settings_may_change_when_the_task_lists_the_file_and_names_the_linter() -> None:
    args = "pyproject.toml", "", "[tool.ruff]\nline-length = 100\n"
    assert codelint.loosened(*args, "Set ruff's line length to 100", ["pyproject.toml"]) == []
    assert codelint.loosened(*args, "Set ruff's line length to 100", ["src/x.py"])
    assert codelint.loosened(*args, "Add a dependency", ["pyproject.toml"])


# A linter that can't run ---------------------------------------------------------------------------------------------

def test_a_linter_the_task_broke_doesnt_pass_and_one_that_was_broken_doesnt_block(ruffed, fake) -> None:
    state, _ = go(ruffed, fake, [write("tests/test_x.py", FIX), write("ruff.toml", "broken")])
    assert not state["done"]
    (ruffed.alpha_repo / "ruff.toml").write_text("broken")
    git_commit_all(ruffed.alpha_repo)
    wt = Path(worktree.create(plain(ruffed), "again").record.path)
    base = git(wt, "rev-parse", "HEAD").strip()
    (wt / "src/new.py").write_text("X = 1\n")
    r = linting.check(plain(ruffed), wt, base, Runner())
    assert r.held and "couldn't run now or at the start, so it checked nothing: ruff failed" in r.guard().detail
    (wt / "src/new.py").write_text("X = 1  # noqa\n")
    assert not linting.check(plain(ruffed), wt, base, Runner()).held, "a broken linter hides no suppression"


def test_nothing_starts_when_the_linter_isnt_installed(ruffed, fake) -> None:
    make_plan(ruffed, task("t1"))
    (venv.venv_path("alpha", ruffed.alpha_repo) / "bin" / "ruff").unlink()
    with pytest.raises(RunError, match="`ruff check` is this project's lint, but ruff isn't installed in alpha.*Nothing was started"):
        runner_for(ruffed, fake, UI(), Runner()).run("mathx")
    goal(ruffed)
    with pytest.raises(GoalError, match="isn't installed in alpha"):
        make_loop(ruffed, fake, UI(), Runner()).start("hello")
    assert not worktree.records("alpha")


@pytest.mark.parametrize("line, words", [
    ('lint = "eslint ."', "must start with a linter"), ('lint = "ruff format"', "must start with `ruff check`"), ("lint = 3", "must start with"),
    ('lint = "mypy"', "sandbox.allow doesn't list")])
def test_daedalus_toml_refuses_a_linter_it_cant_read(line, words) -> None:
    import tomllib

    with pytest.raises(SandboxConfigError, match=words):
        parse(tomllib.loads(f'[sandbox]\nallow = ["pytest", "ruff", "eslint"]\n{line}\n'))


# What each linter really prints ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("program, output, found", [
    ("ruff", "src/a.py:1:8: F401 [*] `os` imported but unused\nsrc/b.py:1:7: invalid-syntax: Expected a parameter\nFound 2 errors.\n"
             "[*] 1 fixable with `--fix`.\n", [("src/a.py", 1, "F401", True), ("src/b.py", 1, "invalid-syntax", True)]),
    ("flake8", "src/a.py:4:1: E302 expected 2 blank lines, found 1\n", [("src/a.py", 4, "E302", True)]),
    ("pylint", "************* Module a\nsrc/a.py:7:15: E0602: Undefined variable 'undefined' (undefined-variable)\n"
               "src/a.py:1:0: W0611: Unused import os (unused-import)\n", [("src/a.py", 7, "E0602", True), ("src/a.py", 1, "W0611", False)]),
    ("mypy", "src/a.py:5:5: note: By default the bodies\nsrc/b.py:1: error: Expected a parameter  [syntax]\n",
     [("src/b.py", 1, "syntax", True)]),
])
def test_reading_what_linters_print(program, output, found) -> None:
    assert [(f.path, f.line, f.code, f.error) for f in codelint.parse(program, output)] == found


# The tool, and the notes -------------------------------------------------------------------------------------------------

def test_the_lint_tool_says_the_same_and_uses_no_try(ruffed, fake) -> None:
    state, _ = go(ruffed, fake, [write("src/new.py", "import os\n"), ("lint", {}), write("src/new.py", "Y = 1\n"),
                                 write("tests/test_x.py", FIX), ("lint", {})])
    said = [m["content"] for m in fake.bodies()[1]["messages"] if m["role"] == "tool"]
    assert "src/new.py:1: F401" in said[1] and "Nothing your changes added" in said[4]
    assert state["done"] and len(state["iterations"]) == 1


def test_an_agent_that_runs_the_linter_by_hand_is_told_it_runs_for_them(ruffed, monkeypatch, tmp_path) -> None:
    """Commit 23.0: it can't work in the sandbox, so it's refused before anything runs. Another of the program's commands isn't."""
    ran = []
    monkeypatch.setattr(toolset.runner, "run", lambda _s, argv, _wt: ran.append(argv) or RunResult(0, "", "", 0.1, False))
    (tmp_path / "copy").mkdir()
    s = replace(plain(ruffed), worktree=tmp_path / "copy")
    for argv in (["ruff", "check", "src"], ["ruff"], ["ruff", "check"]):
        with pytest.raises(PolicyError, match="lint runs by itself after every try"):
            toolset.run(s, argv)
    assert ran == [] and toolset.run(s, ["ruff", "--version"])["exit_code"] == 0
    (ruffed.alpha_repo / "daedalus.toml").write_text('[sandbox]\nallow = ["pytest", "ruff"]\n')
    assert toolset.run(s, ["ruff", "check", "src"])["exit_code"] == 0, "with no project lint, nothing else runs it"


def test_with_no_linter_only_notes_are_checked(proj, fake) -> None:  # noqa: F811
    assert load_config(proj.alpha_repo).lint == ()
    state, runner = go(proj, fake, [write("tests/test_x.py", FIX), write("src/new.py", "import os  # noqa\n")])
    assert state["done"] and runner.lint_calls == [] and not [g for g in state["iterations"][0]["guards"] if g["name"] == "lint"]


def test_a_note_this_run_wrote_counts_and_the_vaults_others_dont(proj, fake) -> None:  # noqa: F811
    s = plain(proj)
    place = messages.Place("alpha", "backend", "r1", 1)
    before = [list(f.key) for f in linting.note_errors(s)]
    freenotes.write_note(s, place, "concepts/rows.md", NOTE, "rows")
    path = proj.alpha / "concepts/rows.md"
    path.write_text(path.read_text() + "\nSee [[nowhere]].\n")  # as if apply's own check had let it through
    check = lambda run: linting.check(s, proj.alpha_repo, "HEAD", Runner(), run_id=run, notes_before=before)  # noqa: E731
    assert [f.path for f in check("r1").new] == ["concepts/rows.md"] and not check("r1").guard().held
    assert check("another").new == []
