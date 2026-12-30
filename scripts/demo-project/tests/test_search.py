from planner.routing.search import find
from planner.routing.trip import WALK


def test_one_line_all_the_way_is_one_leg():
    trip = find("harbour", "university", 540)
    assert [leg.line for leg in trip.legs] == ["1"]
    assert (trip.leaves, trip.arrives, trip.changes) == (540, 557, 0)


def test_it_changes_where_two_lines_meet():
    trip = find("harbour", "airfield", 540)
    assert [leg.line for leg in trip.legs if leg.line != WALK] == ["1", "7"]
    assert trip.changes == 1


def test_a_short_way_is_walked():
    trip = find("theatre", "library", 0)
    assert [leg.line for leg in trip.legs] == [WALK]


def test_each_leg_starts_where_the_last_one_ended():
    trip = find("island", "botanic", 600)
    for before, after in zip(trip.legs, trip.legs[1:]):
        assert before.end == after.start and before.arrives <= after.leaves


def test_after_the_last_ferry_there_is_no_trip():
    assert find("harbour", "island", 1300) is None
