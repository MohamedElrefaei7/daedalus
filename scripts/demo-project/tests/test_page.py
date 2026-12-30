from planner.web.app import answer


def test_the_first_page_asks_where_to():
    status, page = answer("/")
    assert status == 200 and "Find a trip" in page


def test_a_trip_is_shown_leg_by_leg():
    status, page = answer("/trip", "from=harbour&to=university&after=9:00")
    assert status == 200
    assert "Harbour to University" in page and "Tram 1 to University, arrives 09:17" in page


def test_the_last_search_is_still_there():
    answer("/trip", "from=mill&to=stadium&after=8:30")
    _, page = answer("/")
    assert '<option value="mill" selected>' in page and 'value="8:30"' in page


def test_it_says_what_to_put_right():
    status, page = answer("/trip", "from=harbour&to=harbour&after=9:00")
    assert status == 400 and "You&#x27;re there already." in page


def test_it_says_when_nothing_goes_any_more():
    _, page = answer("/trip", "from=harbour&to=island&after=22:00")
    assert "Nothing goes from Harbour to Gull Island after 22:00 today." in page


def test_no_such_page():
    assert answer("/nowhere")[0] == 404
