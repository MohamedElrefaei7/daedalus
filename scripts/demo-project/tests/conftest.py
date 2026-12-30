import pytest


@pytest.fixture(autouse=True)
def own_shelf(tmp_path, monkeypatch):
    """Every test has a shelf of its own, with nothing on it."""
    monkeypatch.setenv("PLANNER_SHELF", str(tmp_path / "shelf"))
