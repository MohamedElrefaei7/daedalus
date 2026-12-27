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

from daedalus.app import describe, workspace
from daedalus.core import context

WORDS = ("schedule", "timetable", "router", "transfer", "alerts", "ranking", "fares", "stops", "geometry", "saved_trips", "realtime", "i18n", "db")
DIRS = ("src/api", "src/web/components", "src/routing/walk", "docs", "tests/integration/api", "scripts", "config", "src/a", "infra/modules/network",
        "alpha:concepts", "alpha:decisions", "alpha:plans", "shared:practices", "migrations", "src/pipeline/readers", "web/static")


def generated(seed: int) -> dict:
    """A project as /api/graph gives it, with names as long as real ones."""
    r = random.Random(seed)
    folders = {}
    for d in r.sample(DIRS, r.randint(1, len(DIRS))) + [f"src/pkg{n:02d}" for n in range(r.choice([0, 0, 0, 12, 40]))]:
        many = r.random() < .03
        folders[f"{d}/"] = [f"{d}/{'_'.join(r.choices(WORDS, k=r.randint(1, 5)))}_{k}.py" for k in range(450 if many else r.randint(1, 40))]
    agents = ["orchestrator", "backend", "tests", *(f"agent-{n}" for n in range(r.randint(0, 7)))]
    return {"project": "alpha", "agents": {a: {} for a in agents}, "links": [], "folders": [
        {"id": f, "collapsed": len(files) > workspace.COLLAPSE_AT,
         "name": describe.folder_label(f.rstrip("/"), len(files), len(files) > workspace.COLLAPSE_AT),
         "files": [{"id": x, "name": x.rpartition("/")[2], "note": False} for x in files]}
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
