"""Finished plans, a suite that really looks at the code, and what git was really told, for the tests of the version actions."""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest
from conftest import git
from test_loop import plain, proj  # noqa: F401  (a fixture)
from test_planrun import make_plan, task

from daedalus.core import goals, planruns, worktree
from daedalus.core.session import Session
from daedalus.sandbox.runner import RunResult
from daedalus.terminal import versions as acts


class Suite:
    """The whole suite, without a sandbox: a test file passes while every ``# needs <path>: <text>`` in it holds."""

    def __init__(self) -> None:
        self.ran: list[Path] = []
        self.before = lambda wt: None

    def __call__(self, session, argv, wt, **_kw) -> RunResult:
        assert tuple(argv) == goals.SUITE_ARGV
        wt = Path(wt)
        self.ran.append(wt)
        self.before(wt)
        good, bad = [], []
        for t in sorted((wt / "tests").glob("test_*.py")):
            needs = re.findall(r"^# needs (\S+): (.*)$", t.read_text(), re.M)
            ok = all((wt / p).is_file() and text in (wt / p).read_text() for p, text in needs)
            (good if ok else bad).append(f"tests/{t.name}::test_it")
        out = "".join(f"PASSED {t}\n" for t in good) + "".join(f"FAILED {t} - nope\n" for t in bad)
        return RunResult(1 if bad else 0, f"{out}{f'{len(bad)} failed, ' if bad else ''}{len(good)} passed in 0.01s\n", "", 0.0, False)


def finished(w, slug: str, files: dict[str, str], owned: list[str] | None = None, status: str = "done") -> planruns.PlanRun:
    """An approved plan whose one task wrote ``files``, on its own branch, not in the project yet."""
    s = plain(w)
    owns = [*(owned or sorted(files)), "tests/test_x.py"]
    p = make_plan(w, task("t1", files=owns), slug=slug)
    rec = worktree.create(s, f"plan-{slug}-v1").record
    write(Path(rec.path), files)
    worktree.commit(Session(w.registry, "alpha", worktree=Path(rec.path)), f"{slug} work")
    run = planruns.create(plan_change_id=p.id, project="alpha", slug=slug, version=1, branch=rec.branch, worktree_path=rec.path, wt_slug=rec.slug,
                          task_rows=[("t1", slug)])
    planruns.set_task(run.id, "t1", status="done", base=rec.base, started_at="2026-01-01T00:00:00+00:00")
    planruns.set_run(run.id, status, ended=True, text="the full suite passed (2 passed)")
    return planruns.get(run.id)


def write(root: Path, files: dict[str, str | None]) -> None:
    for rel, text in files.items():
        if text is None:
            (root / rel).unlink()
            continue
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)


def commit(w, files: dict[str, str | None], message: str = "his own") -> str:
    write(w.alpha_repo, files)
    git(w.alpha_repo, "add", "-A")
    git(w.alpha_repo, "commit", "-q", "-m", message)
    return git(w.alpha_repo, "rev-parse", "HEAD").strip()


def code(w) -> dict[str, str]:
    """Every file of the project's last commit, without the notes."""
    names = git(w.alpha_repo, "ls-tree", "-r", "--name-only", "HEAD").split()
    return {n: git(w.alpha_repo, "show", f"HEAD:{n}") for n in names if not n.startswith("vault/")}


def on_disk(w) -> dict[str, str]:
    """The same from the folder itself, unsaved and new files too."""
    root = w.alpha_repo
    return {str(p.relative_to(root)): p.read_text() for p in sorted(root.rglob("*")) if p.is_file() and p.relative_to(root).parts[0] not in (".git", "vault")}


def spy_git(monkeypatch) -> list[tuple[str, list[str]]]:
    """★ Every git call that's really made: (the folder, its arguments)."""
    seen: list[tuple[str, list[str]]] = []
    real = subprocess.Popen.__init__

    def init(self, args, *a, **kw):
        if isinstance(args, (list, tuple)) and args and os.path.basename(str(args[0])) == "git":
            argv = [str(x) for x in args[1:]]
            where = os.path.realpath(argv[argv.index("-C") + 1]) if "-C" in argv else os.path.realpath(kw.get("cwd") or ".")
            seen.append((where, argv))
        return real(self, args, *a, **kw)
    monkeypatch.setattr(subprocess.Popen, "__init__", init)
    return seen


@pytest.fixture
def w(proj, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(acts, "COPIES_ROOT", tmp_path / "copies")
    return proj


@pytest.fixture
def suite() -> Suite:
    return Suite()


def key(run) -> str:
    return f"plan:{run.id}"
