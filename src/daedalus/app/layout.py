"""★ Where everything in the workspace's graph sits (commit 17b). The only code that decides a position.

The page draws whatever this returns, agents included, so a better layout can replace it without touching the
drawing. Positions come from sorted names alone, so they never jump: a folder's place depends only on which folders
there are, and a file's only on its own folder's files.

A place is a fraction of the stage (0 to 1); a file is an offset in pixels from its folder.
"""

from __future__ import annotations

import math
from typing import Any, Mapping, Sequence

MIDDLE = (.5, .46)  # the orchestrator; every other agent sits evenly round it
ROUND = (.2, .24)  # how far, across and down: the stage is wider than it's tall
GOLDEN = (math.sqrt(5) - 1) / 2
FAN = (math.radians(-20), math.radians(200))  # files hang beside and below their folder; its name is above


def _on_edge(i: int, n: int) -> tuple[float, float]:
    """The i-th of n places round the stage's edge, clockwise from the top: a rounded rectangle, not a circle, because
    the stage is wider than it's tall."""
    a = 2 * math.pi * (i + .5) / n - math.pi / 2
    c, s = math.cos(a), math.sin(a)
    return .5 + .42 * math.copysign(abs(c) ** .6, c), .48 + .37 * math.copysign(abs(s) ** .6, s)


def team(agents: Sequence[str]) -> dict[str, list[float]]:
    """Where each agent sits: the first in the middle, the rest evenly round it, never straight below, where the line
    to Mohamed runs. Another agent moves the others round; the page slides them there."""
    out = {a: list(MIDDLE) for a in agents[:1]}
    others = agents[1:]
    start = math.pi / 2 + math.pi / max(1, len(others))
    for i, a in enumerate(others):
        t = start + 2 * math.pi * i / len(others)
        out[a] = [round(MIDDLE[0] + ROUND[0] * math.cos(t), 4), round(MIDDLE[1] + ROUND[1] * math.sin(t), 4)]
    return out


def place(folders: Mapping[str, Sequence[str]], agents: Sequence[str]) -> dict[str, Any]:
    names = sorted(folders)
    out: dict[str, Any] = {"folders": {}, "files": {}, "you": [.5, 1.0], "agents": team(agents)}
    crowd = min(1.0, 14 / max(1, len(names)))  # more folders, tighter ones
    for i, folder in enumerate(names):
        x, y = _on_edge(i, len(names))
        out["folders"][folder] = [round(x, 4), round(y, 4)]
        files = sorted(folders[folder])
        step = min(13.0, 78 / math.sqrt(max(1, len(files)))) * max(.6, crowd)
        for k, f in enumerate(files):
            r = 28 + step * math.sqrt(k * 1.6)
            a = FAN[0] + (FAN[1] - FAN[0]) * ((.5 + k * GOLDEN) % 1)
            out["files"][f] = [round(math.cos(a) * r, 1), round(math.sin(a) * r, 1)]
    return out
