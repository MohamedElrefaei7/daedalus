"""What somebody asked for on the page, checked."""

from dataclasses import dataclass
from urllib.parse import parse_qs

from planner.data.stops import named
from planner.words.times import read_clock


@dataclass(frozen=True)
class Asked:
    start: str
    end: str
    after: int


class Wrong(ValueError):
    """What to put right, in words for whoever typed it."""


def fields(query: str) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(query).items()}


def read(typed: dict[str, str]) -> Asked:
    start, end = named(typed.get("from", "")), named(typed.get("to", ""))
    if start is None or end is None:
        raise Wrong("Choose a stop to start from and one to go to.")
    if start == end:
        raise Wrong("You're there already.")
    after = read_clock(typed.get("after", ""))
    if after is None:
        raise Wrong("Write a time like 9:05.")
    return Asked(start.id, end.id, after)
