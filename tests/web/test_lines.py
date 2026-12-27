"""Lines go round the agents (commit 22f): five minutes of ten agents at work, on the page's own graph.

The schedule comes from a fixed seed, and the clock is the test's. Only settled lines are measured, every half second.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from daedalus.app import layout

TEAM = ["orchestrator", "accessibility", "backend", "database", "docs", "pipeline", "routing", "security", "tests", "web"]
DIRS = ("src/auth", "src/api", "src/models", "src/db", "src/pipeline", "src/routing", "infra", "practices", "tests/routing", "tests/api",
        "tests/web", "web/pages", "web/components", "web/styles", "logs", "components", "docs", "concepts", "decisions", "plans")
STAGES = {"1440": (1440, 640), "1440 low": (1440, 440), "1100": (1100, 560), "880": (880, 440), "400": (400, 440)}


def project(each: int) -> dict:
    """A project of 20 folders with `each` files, as /api/graph gives it."""
    folders = {f"{d}/": [f"{d}/file_{i}.py" for i in range(each)] for d in DIRS}
    at = layout.place(folders, TEAM)
    files = [f for v in folders.values() for f in v]
    return {"project": "alpha", "you": at["you"], "agents": at["agents"],
            "links": [[files[i * 7 % len(files)], files[(i * 31 + 13) % len(files)]] for i in range(20 if each == 5 else 400)],
            "folders": [{"id": f, "name": f, "at": at["folders"][f], "collapsed": False,
                         "files": [{"id": x, "name": x, "off": at["files"][x], "note": False} for x in v]} for f, v in folders.items()]}


def watch(each: int, size: tuple[int, int], minutes: float, timed: bool = False) -> dict:
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node isn't installed, so the lines weren't checked")
    given = json.dumps({"graph": project(each), "size": size, "minutes": minutes, "timed": timed})
    proc = subprocess.run([node, str(Path(__file__).parent / "js/lines_check.mjs")], input=given, capture_output=True, text=True, timeout=240)
    assert proc.returncode == 0, proc.stderr[-3000:]
    return json.loads(proc.stdout)


@pytest.mark.parametrize("stage", STAGES)
def test_five_minutes_of_ten_agents(stage) -> None:
    """Break 1 to 5 and 7 target. One run is measured for everything, since each takes seconds; all that's wrong is listed."""
    got = watch(5, STAGES[stage], 5)
    wrong = [what for bad, what in (
        (got["lines"] < 4000, "too few lines to say anything"),
        (got["through"], f"{got['through']} lines run through an agent or its arrows: " + "; ".join(got["examples"])),
        (got["own"], f"{got['own']} lines run through their own agent"),
        (got["longer"] > 1.06, "the lines go a long way round"),
        (got["kink"] > 30, f"a line turns {got['kink']:.0f}° between two of its points"),
        (got["flips"], f"{got['flips']} lines changed to the other side of an agent"),
        (got["off"] > 5, f"an arrow points {got['off']:.0f}° away from its line"),
        (got["unreached"], f"{got['unreached']} lines stop short of their file"),
        (got["outside"], f"{got['outside']} lines leave the stage"),
        (got["idle"], f"{got['idle']} routes were worked out while nothing changed"),
        (got["left"], "the work never ends"),
        # one way for each line, and a shape for each new place its arrows rest
        (got["worked"] > 4 * got["born"], f"{got['worked']} routes were worked out for {got['born']} lines"),
    ) if bad]
    assert not wrong, "\n".join(wrong)


def test_routing_never_holds_up_a_frame_with_2000_files() -> None:
    """Break 5 target. On a busy machine one frame in thousands takes longer whatever the code does, so it's measured again, twice
    at most: code that's too slow is too slow every time."""
    for _ in range(3):
        got = watch(100, STAGES["1440"], 1, timed=True)
        if got["slowest"] <= 8:
            break
    assert got["slowest"] <= 8, f"routing took {got['slowest']:.1f} ms of one frame"
    assert got["through"] == 0, "; ".join(got["examples"])
