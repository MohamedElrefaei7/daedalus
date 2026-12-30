"""Which stops are close enough to walk between, and how long it takes."""

from functools import cache
from math import ceil, hypot

from planner.data.stops import STOPS

METRES_A_MINUTE = 75
FARTHEST = 600


@cache
def nearby(stop: str) -> tuple[tuple[str, int], ...]:
    """(another stop, the minutes on foot), the nearest first."""
    here, out = STOPS[stop], []
    for other in STOPS.values():
        metres = hypot(other.x - here.x, other.y - here.y)
        if other.id != stop and metres <= FARTHEST:
            out.append((other.id, ceil(metres / METRES_A_MINUTE)))
    return tuple(sorted(out, key=lambda o: o[1]))
