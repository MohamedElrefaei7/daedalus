import pytest

from planner.routing.search import find
from planner.words import legs
from planner.words.times import clock, how_long, read_clock


def test_times_are_said_plainly():
    assert (clock(545), clock(1445)) == ("09:05", "00:05")
    assert (how_long(17), how_long(60), how_long(75)) == ("17 min", "1 h", "1 h 15 min")


@pytest.mark.parametrize("typed", ["", "9", "9:5", "24:00", "ten"])
def test_what_isnt_a_time_isnt_guessed(typed):
    assert read_clock(typed) is None


def test_a_trip_in_a_sentence():
    trip = find("harbour", "university", 540)
    assert legs.trip(trip) == "09:00 to 09:17, 17 min, no changes"
    assert legs.leg(trip.legs[0]) == "Tram 1 to University, arrives 09:17"
