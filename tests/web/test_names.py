"""Commit 22d: every name on the graph that shows can be read, at every size, and a press answers at once however much Claude
sees."""

from __future__ import annotations

import json
import random
import shutil
import subprocess
import time
from pathlib import Path

import pytest
from core_conftest import git_commit_all, write_raw
from fakes import FakeDeepSeek
from test_loop import plain, proj  # noqa: F401  (a fixture)
from test_several import BEARER
from web_helpers import action, client, make_server, tab

from daedalus.app import describe, layout, workspace
from daedalus.core import context

WORDS = ("schedule", "timetable", "router", "transfer", "alerts", "ranking", "fares", "stops", "geometry", "saved_trips", "realtime", "i18n", "db")
DIRS = ("src/api", "src/web/components", "src/routing/walk", "docs", "tests/integration/api", "scripts", "config", "src/a", "infra/modules/network",
        "alpha:concepts", "alpha:decisions", "alpha:plans", "shared:practices", "migrations", "src/pipeline/readers", "web/static")


def generated(seed: int) -> dict:
    """A project as /api/graph gives it: the real layout, with names as long as real ones."""
    r = random.Random(seed)
    folders = {}
    for d in r.sample(DIRS, r.randint(1, len(DIRS))) + [f"src/pkg{n:02d}" for n in range(r.choice([0, 0, 0, 12, 40]))]:
        many = r.random() < .03
        folders[f"{d}/"] = [f"{d}/{'_'.join(r.choices(WORDS, k=r.randint(1, 5)))}_{k}.py" for k in range(450 if many else r.randint(1, 40))]
    agents = ["orchestrator", "backend", "tests", *(f"agent-{n}" for n in range(r.randint(0, 7)))]
    at = layout.place(folders, agents)
    return {"project": "alpha", "you": at["you"], "agents": at["agents"], "links": [], "folders": [
        {"id": f, "at": at["folders"][f], "collapsed": len(files) > workspace.COLLAPSE_AT,
         "name": describe.folder_label(f.rstrip("/"), len(files), len(files) > workspace.COLLAPSE_AT),
         "files": [{"id": x, "name": x.rpartition("/")[2], "note": False, "off": at["files"][x]} for x in files]}
        for f, files in sorted(folders.items())]}


@pytest.mark.parametrize("part", range(4))  # side by side, since one after another they take 20 seconds
def test_names_never_overlap_and_what_shows_on_hover_stays_on_the_screen(part) -> None:
    """Break 1 target: 200 generated projects at each width, drawn by the page's own graph."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node isn't installed, so the graph's names weren't checked")
    lines = "\n".join(json.dumps(generated(n)) for n in range(part * 50, part * 50 + 50))
    proc = subprocess.run([node, str(Path(__file__).parent / "js/names_check.mjs")], input=lines, capture_output=True, text=True, timeout=240)
    assert proc.returncode == 0, proc.stderr[-3000:]
    got = json.loads(proc.stdout)
    assert got["count"] == 0, f"{got['count']} names can't be read: " + "\n".join(got["wrong"])
    assert got["projects"] == 50 and got["shown"] > 10_000, got


@pytest.fixture
def big(proj):  # noqa: F811
    """2,000 files, all of them in Claude's set but one folder's."""
    for n in range(2000):
        write_raw(proj.alpha_repo, f"src/pkg{n % 50:02d}/part_{n}.py", f"X = {n}\n")
    git_commit_all(proj.alpha_repo)
    context.add(plain(proj), [f"src/pkg{n:02d}/" for n in range(49)])
    return proj


def test_a_press_answers_at_once_with_2000_files_in_the_set(big, monkeypatch) -> None:
    """Break 3 target. ★ It used to start git once per folder in the set, several times per press."""
    srv = make_server(big, FakeDeepSeek())
    started = []
    real = subprocess.Popen.__init__
    took = []
    with client(srv) as c, tab(c) as (ws, _):
        first = c.get("/api/seen", headers=BEARER).json()
        assert len(first["files"]) == 1960
        monkeypatch.setattr(subprocess.Popen, "__init__", lambda self, *a, **k: started.append(a) or real(self, *a, **k))
        for n in range(6):
            path, what = (f"src/pkg03/part_{3 + 50 * n}.py", "context_rm") if n % 2 else (f"src/pkg49/part_{49 + 50 * n}.py", "context_add")
            at = time.process_time()  # this process's own work: a busy machine doesn't count, and programs are counted below
            assert action(ws, what, {"paths": [path]}, aid=f"p{n}")["ok"]
            seen = c.get("/api/seen", headers=BEARER).json()
            took.append(time.process_time() - at)
            assert (path in seen["files"]) == (what == "context_add"), "it answered with what was there before"
    assert len(started) <= 6, f"{len(started)} programs were started for 6 presses"
    assert min(took) < .1, f"a press took {min(took) * 1000:.0f} ms"


def test_an_answer_thats_kept_is_never_a_stale_one(proj) -> None:  # noqa: F811
    """What a look found is used again only while nothing it depends on has changed."""
    s, repo = plain(proj), proj.alpha_repo
    for n in ("a", "b"):
        write_raw(repo, f"src/kept/{n}.py", "X = 1\n")
    git_commit_all(repo)
    context.add(s, ["src/kept/"])

    def now():
        (size,), skipped = context.sizes(s, context.active("alpha").entries)
        same, _ = context.items(s, context.active("alpha").entries)
        assert (size.chars, size.files) == (sum(len(i.text) for i in same if i.text is not None), sum(i.text is not None for i in same))
        return size.chars, size.files, [k["path"] for k in skipped]

    assert now() == (12, 2, [])
    (repo / "src/kept/a.py").write_text("X = 22\n")
    assert now() == (13, 2, [])
    (repo / "src/kept/b.py").write_bytes(b"\0\1")
    assert now() == (7, 1, []), "a file that became binary still counts"
    (repo / "src/kept/b.py").unlink()
    assert now() == (7, 1, ["src/kept/b.py"])
    (repo / "src/kept/b.py").symlink_to("/etc/hosts")
    assert now() == (7, 1, ["src/kept/b.py"]), "it follows a link out of the project"
    write_raw(repo, "src/kept/c.py", "Y\n")
    assert now()[1] == 1, "a file git doesn't know is in it"
    (repo / "src/kept/b.py").unlink()
    git_commit_all(repo)
    assert now() == (9, 2, [])
    (repo / "src/kept").rename(repo / "src/gone")
    (repo / "src/kept").symlink_to(proj.alpha / ".obsidian") if (proj.alpha / ".obsidian").exists() else None
    assert now()[1] == 0
