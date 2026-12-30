"""The first plan of a project that has nothing in it (commit 26b): no test result to compare with, no folder a role's files match, no file to
read. On ``computer``: only the programs and the model are made up."""

from __future__ import annotations

import pytest
from computer import computer  # noqa: F401  (a fixture)
from core_conftest import git
from test_loop import UI, turn
from test_planrun import statuses

from daedalus.app import describe
from daedalus.core import beginning, plans, worktree
from daedalus.core.registry import load_registry
from daedalus.core.session import Session
from daedalus.sandbox import runner
from daedalus.terminal import checkup, planrun
from daedalus.terminal import versions as acts
from daedalus.terminal.config import Config

PYTEST = {"name": "pytest", "for": "A tool for testing the server", "from": "python", "dev": True}
VITEST = {"name": "vitest", "for": "A tool for testing the page", "from": "npm", "dev": True}
CHECK = {"name": "The page's tests", "kind": "test", "run": "vitest run"}


@pytest.fixture(autouse=True)
def set_up(monkeypatch, computer):  # noqa: F811
    """The real checkup, on the pretend computer."""
    monkeypatch.setattr(checkup.sandbox_exec, "spawn", computer)
    monkeypatch.setattr(checkup, "_kept", {})
    monkeypatch.setattr(checkup, "_asked", {})


@pytest.fixture
def atlas(gworld, computer, monkeypatch, tmp_path) -> Session:  # noqa: F811
    monkeypatch.setattr(worktree, "WORKTREE_ROOT", tmp_path / "worktrees")
    beginning.begin("Atlas", str(gworld.root / "code/Atlas"), "A atlas.\n", registry_path=gworld.registry_path)
    return Session(load_registry(gworld.registry_path), "Atlas")


def task(tid, agent, files, ref, **kw) -> dict:
    run = "vitest run" if ".test." in ref else "pytest -q"
    return {"id": tid, "agent": agent, "goal": "red" if agent == "tests" else "green", "after": [], "summary": f"task {tid}", "files": files, "red_test": [ref],
            "done_when": f"{run} {ref.split('::')[0]}", "max_iterations": 2, "budget_usd": 0.2, **kw}


PY = ("tests/test_score.py::test_score", "tests/test_score.py", "src/score.py", "def test_score():\n    pass\n# needs src/score.py: def score\n", "def score():\n    return 1\n")
WEB = ("src/page.test.js::it shows", "src/page.test.js", "src/page.js", 'test("it shows", () => {}); // needs src/page.js: show\n', "export const show = 1;\n")
KINDS = {"python": ([PY], [PYTEST], []), "web": ([WEB], [VITEST], [CHECK]), "both": ([PY, WEB], [PYTEST, VITEST], [CHECK])}


def first_plan(s, kind) -> tuple[str, list]:
    parts, packages, checks = KINDS[kind]
    tasks, turns, last = [], [], []
    for i, (ref, test, code, _t, _c) in enumerate(parts):
        tasks += [task(f"t{2 * i + 1}", "tests", [test], ref, after=last), task(f"t{2 * i + 2}", "backend", [code], ref, after=[f"t{2 * i + 1}"], protected=[test])]
        last = [f"t{2 * i + 2}"]
    for _ref, test, code, t, c in parts:
        turns += [*turn(("write_code", {"rel_path": test, "content": t})), *turn(("write_code", {"rel_path": code, "content": c}))]
    fm = {"title": "The first piece", "summary": "The start of the atlas.", "decisions": [], "tasks": tasks, "packages": packages}
    if checks:
        fm["checks"] = checks
    return plans.submit(s, "claude", "first", fm, "Why.", daily_cap=1.0, asked=["Make the first piece"]).proposal.id, turns


@pytest.mark.as_shipped
@pytest.mark.parametrize("kind", KINDS)
def test_the_first_plan_is_approved_run_and_added(atlas, fake, kind) -> None:
    """★ Break 3 target."""
    ui = UI()
    try:
        pid, turns = first_plan(atlas, kind)
        plans.approve_plan(atlas, pid, daily_cap=1.0)
        stuck = [i.text for i in checkup.look(atlas, runner.run).blocking()]
        fake.responses += turns
        run = planrun.PlanRunner(atlas, fake.client(), Config(), "s", ui, runner=runner.run).run("first")
        a = acts.add(atlas, f"plan:{run.id}", runner=runner.run)
    except Exception as e:  # noqa: BLE001
        pytest.fail(f"a first plan with {kind} can't be approved, run and added: {e}")
    assert not stuck and run.status == "done", (stuck, statuses(run.id), ui.said)
    repo = atlas.active_repo
    assert all((repo / code).is_file() and (repo / test).is_file() for _, test, code, _, _ in KINDS[kind][0])
    assert "unchecked" not in a.detail and git(repo, "status", "--porcelain") == ""


@pytest.mark.as_shipped
def test_nothing_is_wrong_and_nothing_passed_while_theres_nothing_to_test(atlas) -> None:
    """★ Break 4 target."""
    found = checkup.look(atlas, runner.run)
    rows = {r["key"]: r for r in checkup.view(found)["rows"]}
    assert checkup.known(atlas) == found, "it looks different before he presses Check"
    assert found.to_look_at() == 0 and not found.blocking() and not [r for r in rows.values() if r["state"] in ("problem", "unknown")]
    for key in ("commands", "tests", "lock", "start"):
        assert rows[key]["mark"] == "·", f"{rows[key]['mark']} {rows[key]['text']}: nothing was tested, so it neither passed nor failed"
    said = " ".join(f"{r['text']} {r['how']}" for r in rows.values())
    assert "pytest" not in said and "no file here matches" not in said, said


@pytest.mark.as_shipped
def test_work_without_a_test_isnt_said_to_be_checked(atlas) -> None:
    """★ Break 4 target: the words when something goes in."""
    checked = acts._check(atlas, "HEAD", runner.run)
    said = describe._checked({"checked": checked.tests})
    assert not checked.tests and said == "There are no tests here, so I couldn't check that it works."
