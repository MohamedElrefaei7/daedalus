"""One leg of a trip, and a whole trip, in a sentence."""

from planner.data.stops import STOPS
from planner.routing.trip import WALK, Leg, Trip
from planner.words.times import clock, how_long


def leg(it: Leg) -> str:
    end = STOPS[it.end].name
    if it.line == WALK:
        return f"Walk to {end}, {how_long(it.arrives - it.leaves)}"
    return f"{it.kind.capitalize()} {it.line} to {end}, arrives {clock(it.arrives)}"


def trip(it: Trip) -> str:
    changes = {0: "no changes", 1: "1 change"}.get(it.changes, f"{it.changes} changes")
    return f"{clock(it.leaves)} to {clock(it.arrives)}, {how_long(it.minutes)}, {changes}"
