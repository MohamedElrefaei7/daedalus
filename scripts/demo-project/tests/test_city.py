from planner.data.lines import LINES
from planner.data.stops import STOPS, named


def test_every_line_stops_where_there_is_a_stop():
    for line in LINES:
        assert set(line.stops) <= set(STOPS), line.name
        assert len(line.minutes) == len(line.stops) - 1, line.name


def test_a_run_goes_both_ways():
    tram = LINES[1]
    assert next(tram.departures()) == [("mill", 330), ("central", 336), ("stadium", 343)]
    assert next(tram.departures(forward=False)) == [("stadium", 330), ("central", 337), ("mill", 343)]


def test_a_stop_is_found_by_what_somebody_types():
    assert named("  fish   MARKET ").id == "fishmarket"
    assert named("Nowhere") is None
