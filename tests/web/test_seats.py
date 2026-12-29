"""A clear graph (commit 23a): no agent covers anything, at any size, and each sits near what it's for. Measured on the page's own graph,
as it's drawn, on the prototype's project."""

from __future__ import annotations

import functools
import itertools
import json
import math
import shutil
import subprocess
from pathlib import Path

import pytest
from graphs import FOLDERS, LIDS, OWNS, SIX, STAGES, TEN, cards, graph

TEAMS = {"six": SIX, "ten": TEN}


@functools.cache
def measured(team: str) -> list[dict]:
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node isn't installed, so the graph wasn't measured")
    given = json.dumps({"graph": graph(TEAMS[team]), "cards": cards(TEAMS[team]), "sizes": STAGES, "lids": LIDS})
    proc = subprocess.run([node, str(Path(__file__).parent / "js/seats_check.mjs")], input=given, capture_output=True, text=True, timeout=240)
    assert proc.returncode == 0, proc.stderr[-3000:]
    return json.loads(proc.stdout)


@pytest.mark.parametrize("team", TEAMS)
def test_no_agent_covers_anything_at_any_size(team) -> None:
    """Break 23a/1 target: files, folders, their names, other agents, and what lies over the graph."""
    got = measured(team)
    assert len(got) == 15 * 3  # each of the fifteen sizes without the strip, with a small one and with a whole one
    assert not [t for s in got for t in s["touches"]], "\n".join(f"{s['size']}: {t}" for s in got for t in s["touches"])
    assert min(s["file"] for s in got) >= 17.9 and min(s["apart"] for s in got) >= 18
    assert not [s["size"] for s in got if s["off"]], "an agent leaves the stage"
    assert all(abs(s["big"] - 1.4 * s["scale"]) < .01 for s in got), "the orchestrator is 1.4 times the others"
    assert min(s["scale"] for s in got) >= .5, "too small to see"


@pytest.mark.parametrize("team", TEAMS)
def test_no_line_between_two_folders_runs_through_an_agent(team) -> None:
    """Break 23a/2 target."""
    got = measured(team)
    assert all(s["roads"] == got[0]["roads"] > 10 for s in got), [s["roads"] for s in got]
    assert not [t for s in got for t in s["through"]], "\n".join(f"{s['size']}: {t}" for s in got for t in s["through"])


@pytest.mark.parametrize("team", TEAMS)
def test_each_agent_sits_near_the_files_its_role_covers(team) -> None:
    """No two agents could change seats and be, together, nearer to what they're for."""
    covers = graph(TEAMS[team])["agents"]
    for s in measured(team):
        want = {}
        for a in TEAMS[team][1:]:
            many = sum(covers[a].values())
            want[a] = [sum(n * s["folders"][d][k] for d, n in covers[a].items()) / many for k in (0, 1)]
        for a, b in itertools.combinations(want, 2):
            now = math.dist(s["agents"][a], want[a]) + math.dist(s["agents"][b], want[b])
            swapped = math.dist(s["agents"][b], want[a]) + math.dist(s["agents"][a], want[b])
            assert now <= swapped + 2, f"{s['size']}: {a} and {b} each sit where the other should"


def test_the_measured_project_is_the_prototypes() -> None:
    assert len(FOLDERS) == 20 and len(SIX) == 6 and len(TEN) == 10 and len(STAGES) == 15 * 3 and set(OWNS) == set(TEN)
