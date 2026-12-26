"""★ Where everything in the workspace's graph sits (commit 17b). The only code that decides a position.

The page draws whatever this returns, agents included, so a better layout can replace it without touching the
drawing. Positions come from sorted names alone, so they never jump: a folder's place depends only on which folders
there are, and a file's only on its own folder's files.

A place is a fraction of the stage (0 to 1); a file is an offset in pixels from its folder.
"""

from __future__ import annotations

import bisect
import math
from typing import Any, Mapping, Sequence

MIDDLE = (.5, .46)  # the orchestrator; every other agent sits evenly round it
ROUND = (.27, .3)  # how far, across and down: the stage is wider than it's tall, and lines pass between the agents (22f)
OVAL = 1.5  # how much wider the stage is taken to be when the agents are spaced: more on a wide one, less on a phone's
GOLDEN = (math.sqrt(5) - 1) / 2
FAN = (math.radians(-20), math.radians(200))  # files hang beside and below their folder; its name is above


def _on_edge(i: int, n: int) -> tuple[float, float]:
    """The i-th of n places round the stage's edge, clockwise from the top: a rounded rectangle, not a circle, because
    the stage is wider than it's tall."""
    a = 2 * math.pi * (i + .5) / n - math.pi / 2
    c, s = math.cos(a), math.sin(a)
    return .5 + .42 * math.copysign(abs(c) ** .6, c), .48 + .37 * math.copysign(abs(s) ** .6, s)


def team(agents: Sequence[str]) -> dict[str, list[float]]:
    """Where each agent sits: the first in the middle, the rest round it on an oval, never straight below, where the line
    to Mohamed runs. They're as far apart along the oval as each other, not in angle: that would crowd them at its two
    ends, with no room for a line between them. Another agent moves the others round; the page slides them there."""
    out = {a: list(MIDDLE) for a in agents[:1]}
    others = agents[1:]
    oval = [(ROUND[0] * math.cos(t), ROUND[1] * math.sin(t)) for t in (math.pi / 2 + math.pi * i / 360 for i in range(721))]
    far = [0.0]  # along the oval, from straight below
    for (x, y), (u, v) in zip(oval, oval[1:]):
        far.append(far[-1] + math.hypot((u - x) * OVAL, v - y))
    for i, a in enumerate(others):
        x, y = oval[bisect.bisect_left(far, far[-1] * (i + .5) / len(others))]
        out[a] = [round(MIDDLE[0] + x, 4), round(MIDDLE[1] + y, 4)]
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
