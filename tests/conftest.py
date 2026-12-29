"""`uv run pytest --quick`: every test but the slow ones, for while you work. ★ It never stands for the whole suite, and says so.

Nobody keeps a list of slow tests. A whole run writes down what each test took, in .pytest_cache, and --quick leaves out those
that took SLOW_S or more. One that's new, or that didn't pass, has no time there, so it always runs.
"""

from __future__ import annotations

import pytest

SLOW_S = 0.3
TIMES = "daedalus/times"

_took: dict[str, float] = {}
_failed: set[str] = set()
_left_out = 0


@pytest.fixture(autouse=True)
def asked_first(request, monkeypatch):
    """Most tests are about a finished plan that waits for him. The ones about his standing setting are marked ``as_shipped``."""
    if not request.node.get_closest_marker("as_shipped"):
        from daedalus.core import versions

        monkeypatch.setitem(versions.SETTINGS, "finished", ("ask", "add"))


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--quick", action="store_true", help=f"leave out the tests that took {SLOW_S} s or more in the last whole run")


def is_whole(config: pytest.Config) -> bool:
    """Whether this run is the default suite, all of it: only then is every test timed under the same load."""
    o = config.option
    return (config.args_source is pytest.Config.ArgsSource.TESTPATHS and not o.quick and not o.keyword and not o.collectonly
            and o.markexpr == "not sandbox and not model" and not o.maxfail and not getattr(o, "lf", False) and not o.deselect)


def split(ids: list[str], times: dict[str, float]) -> set[str]:
    """The slow ones among ``ids``."""
    return {i for i in ids if times.get(i, 0) >= SLOW_S}


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    global _left_out
    if not config.option.quick:
        return
    slow = split([i.nodeid for i in items], config.cache.get(TIMES, {}))
    config.hook.pytest_deselected(items=[i for i in items if i.nodeid in slow])
    items[:] = [i for i in items if i.nodeid not in slow]
    _left_out = len(slow)
    if hasattr(config, "workeroutput"):  # under xdist only the workers see the tests
        config.workeroutput["left_out"] = _left_out


@pytest.hookimpl(optionalhook=True)
def pytest_testnodedown(node, error) -> None:
    global _left_out
    _left_out = max(_left_out, getattr(node, "workeroutput", {}).get("left_out", 0))


def pytest_runtest_logreport(report: pytest.TestReport) -> None:
    _took[report.nodeid] = _took.get(report.nodeid, 0) + report.duration
    if report.failed:
        _failed.add(report.nodeid)


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    config = session.config
    if not hasattr(config, "workerinput") and exitstatus in (0, 1) and is_whole(config):
        config.cache.set(TIMES, {i: round(t, 2) for i, t in sorted(_took.items()) if i not in _failed})


def pytest_terminal_summary(terminalreporter, config: pytest.Config) -> None:
    if config.option.quick:
        terminalreporter.write_line(
            f"★ quick: {_left_out} slow test{'s were' if _left_out > 1 else ' was'} NOT run. Run the whole suite (uv run pytest) before a commit." if _left_out else
            "★ quick: no test's time is known yet, so none was left out. The next whole run (uv run pytest) writes them down.", yellow=True)
