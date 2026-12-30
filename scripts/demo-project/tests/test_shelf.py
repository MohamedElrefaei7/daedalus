import pytest

from planner.data import shelf


def test_what_is_put_there_comes_back():
    shelf.put("last_search", {"start": "harbour"})
    assert shelf.get("last_search") == {"start": "harbour"}


def test_nothing_there_gives_the_default():
    assert shelf.get("last_search", {}) == {}


def test_a_name_never_leaves_the_shelf():
    with pytest.raises(ValueError):
        shelf.put("../elsewhere", 1)
