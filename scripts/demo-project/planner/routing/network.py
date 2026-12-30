"""Every ride of the day, from one stop to the next, in the order they leave."""

from dataclasses import dataclass
from functools import cache

from planner.data.lines import LINES


@dataclass(frozen=True)
class Ride:
    leaves: int
    arrives: int
    start: str
    end: str
    line: str
    kind: str
    run: int  # which run of the line: staying on it is not a change


@cache
def rides() -> tuple[Ride, ...]:
    out, run = [], 0
    for line in LINES:
        for forward in (True, False):
            for stops in line.departures(forward):
                run += 1
                out += [Ride(leaves, arrives, a, b, line.name, line.kind, run) for (a, leaves), (b, arrives) in zip(stops, stops[1:])]
    return tuple(sorted(out, key=lambda r: (r.leaves, r.arrives)))
