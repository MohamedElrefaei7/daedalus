"""Plain words (commit 23d): what the checks catch, and what's made when a writer's words can't be shown."""

from __future__ import annotations

import pytest

from daedalus.core import plain

GARBLE = {
    "a path": "Saving trips in src/trips/store.py", "a file name": "A new store.py for trips", "a test": "Checks in tests/test_a.py::test_add",
    "a function": "TripStore.add() for saved trips", "a function with an argument": "A new save(trip)", "a test's name": "test_saves_twice passes",
    "a code name": "A saved_trips table", "a camel name": "A new saveTrip", "a dotted name": "Trips in app.models.trips",
    "a task": "The list that t1 needs", "a plan": "What saved-trips-v2 left out", "an id": "Trips for 01jgq5zkt9e8w3y6v2c4b7n0mh",
    "a commit": "Trips as in 6b2de8e", "a code mark": "A `list` of trips", "bold": "A **list** of trips", "a link": "Trips like [[storage-engine]]",
    "red test": "A red test for trips", "baseline": "Trips on a clean baseline", "worktree": "Trips in a worktree", "blast radius": "Trips with a small blast radius",
}


@pytest.mark.parametrize("what", GARBLE)
def test_garble_is_caught_and_never_made(what: str) -> None:
    """Break 1 target, each kind on its own."""
    text = GARBLE[what]
    assert plain.problems(text, "adds"), f"{what} would reach him"
    made = plain.made(text, "adds")
    assert plain.ok(made, "line"), made


def test_words_he_knows_pass() -> None:
    for text in ("Sign in with GitHub or Google", "Trips saved as CSV or PDF", "A Node.js version that opens on an iPhone", "Prices from $3.50 to $10, and 24/7 support",
                 "Search by stop and/or street", "Works at example.com", "A list (newest first)", "Up to 1,000,000 trips", "The app's first screen", "Trip(s) you saved"):
        assert plain.problems(text, "line") == [], text


@pytest.mark.parametrize("kind", plain.LIMITS)
def test_each_length_is_held_to_the_character(kind: str) -> None:
    """Break 2 target."""
    most = plain.LIMITS[kind]
    assert plain.ok("A" * most, kind)
    assert plain.problems("A" * (most + 1), kind) == [f"it's {most + 1} characters, and the limit is {most}"]
    assert len(plain.made("many words " * 90, kind)) <= most


def test_the_limits_are_the_ones_he_asked_for() -> None:
    assert plain.LIMITS == {"headline": 90, "summary": 140, "adds": 80, "line": 140, "said": 260,
                            "question": 90, "why": 160, "option": 40, "good": 80, "but": 80, "reason": 120}


def test_an_adds_line_says_what_there_will_be() -> None:
    assert "say what there will be" in plain.problems("Implement auth views", "adds")[0]
    assert plain.ok("A sign-in page", "adds") and plain.ok("Support for dark mode", "adds")
    assert plain.ok("Implement auth views", "line"), "only an adds line has to"


def test_the_reason_names_what_was_wrong() -> None:
    (why,) = plain.problems("Trips kept in src/a.py", "adds")
    assert "a file path" in why and "'src/a.py'" in why


def test_what_a_writer_was_told_is_counted_and_starts_again_once_its_taken(gworld) -> None:
    assert [plain.failed("plan a", 3), plain.failed("plan a", 1)] == [1, 2]
    plain.settled("plan a", templated=1)
    assert plain.failed("plan a") == 1, "a text that was taken counts against the next one"
    assert plain.counts() == {"texts": 3, "fields": 5, "templated": 1}
