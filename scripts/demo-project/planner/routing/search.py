"""The trip that arrives first."""

from planner.routing.network import rides
from planner.routing.trip import WALK, Leg, Trip
from planner.routing.walking import nearby


def find(start: str, end: str, after: int) -> Trip | None:
    """The trip from ``start`` to ``end`` that leaves at ``after`` or later and arrives first. None when nothing goes any more."""
    if start == end:
        return None
    best: dict[str, tuple[int, Leg | None]] = {start: (after, None)}
    on_board: set[int] = set()

    def reach(leg: Leg) -> bool:
        if leg.end in best and best[leg.end][0] <= leg.arrives:
            return False
        best[leg.end] = (leg.arrives, leg)
        return True

    def walk_from(stop: str) -> None:
        at = best[stop][0]
        for other, minutes in nearby(stop):
            reach(Leg(WALK, WALK, stop, other, at, at + minutes))

    walk_from(start)
    for ride in rides():
        if end in best and best[end][0] <= ride.leaves:
            break
        if ride.run in on_board or (ride.start in best and best[ride.start][0] <= ride.leaves):
            on_board.add(ride.run)
            if reach(Leg(ride.line, ride.kind, ride.start, ride.end, ride.leaves, ride.arrives)):
                walk_from(ride.end)
    return _back(best, start, end) if end in best else None


def _back(best: dict[str, tuple[int, Leg | None]], start: str, end: str) -> Trip:
    """From the end to the start, with one leg for each line that's ridden."""
    legs: list[Leg] = []
    at = end
    while at != start:
        leg = best[at][1]
        assert leg is not None
        if legs and legs[0].line == leg.line != WALK:
            legs[0] = Leg(leg.line, leg.kind, leg.start, legs[0].end, leg.leaves, legs[0].arrives)
        else:
            legs.insert(0, leg)
        at = leg.start
    if legs[0].line == WALK and len(legs) > 1:  # nobody waits at the second stop when they can wait at home
        first, minutes = legs[0], legs[0].arrives - legs[0].leaves
        legs[0] = Leg(WALK, WALK, first.start, first.end, legs[1].leaves - minutes, legs[1].leaves)
    return Trip(tuple(legs))
