"""A trip: the legs somebody rides or walks, one after another."""

from dataclasses import dataclass

WALK = "walk"


@dataclass(frozen=True)
class Leg:
    line: str  # a line's name, or WALK
    kind: str  # tram, bus, ferry or walk
    start: str  # a stop's id
    end: str
    leaves: int  # minutes after midnight
    arrives: int


@dataclass(frozen=True)
class Trip:
    legs: tuple[Leg, ...]

    @property
    def start(self) -> str:
        return self.legs[0].start

    @property
    def end(self) -> str:
        return self.legs[-1].end

    @property
    def leaves(self) -> int:
        return self.legs[0].leaves

    @property
    def arrives(self) -> int:
        return self.legs[-1].arrives

    @property
    def minutes(self) -> int:
        return self.arrives - self.leaves

    @property
    def changes(self) -> int:
        return max(0, sum(leg.line != WALK for leg in self.legs) - 1)
