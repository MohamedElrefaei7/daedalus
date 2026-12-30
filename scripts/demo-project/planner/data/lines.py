"""The lines of Larkhaven: where each one goes, and when."""

from collections.abc import Iterator
from dataclasses import dataclass


@dataclass(frozen=True)
class Line:
    name: str
    kind: str  # tram, bus or ferry
    stops: tuple[str, ...]
    minutes: tuple[int, ...]  # from each stop to the next
    first: int  # minutes after midnight
    last: int
    every: int

    def departures(self, forward: bool = True) -> Iterator[list[tuple[str, int]]]:
        """Each run of the day: its stops, and the minute it's at each."""
        stops = self.stops if forward else self.stops[::-1]
        minutes = self.minutes if forward else self.minutes[::-1]
        for start in range(self.first, self.last + 1, self.every):
            at, run = start, [(stops[0], start)]
            for stop, takes in zip(stops[1:], minutes):
                at += takes
                run.append((stop, at))
            yield run


LINES = (
    Line("1", "tram", ("harbour", "fishmarket", "customs", "central", "theatre", "library", "university"), (2, 2, 4, 2, 2, 5), 300, 1410, 10),
    Line("2", "tram", ("mill", "central", "stadium"), (6, 7), 330, 1380, 12),
    Line("7", "bus", ("central", "stadium", "airfield"), (8, 14), 270, 1350, 20),
    Line("12", "bus", ("mill", "hospital", "university", "botanic"), (4, 9, 5), 360, 1290, 15),
    Line("F", "ferry", ("harbour", "lighthouse", "island"), (12, 9), 420, 1200, 30),
)
