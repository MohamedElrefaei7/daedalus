"""Fixtures for the browser tests (commit 14a): the core world and the terminal's fake DeepSeek, reused.

FastAPI's TestClient drives HTTP and the WebSocket; no browser is installed or automated.
"""

from __future__ import annotations

import importlib.util
import sys
import threading
from pathlib import Path

import keyring
import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "terminal"))

if "core_conftest" not in sys.modules:
    _spec = importlib.util.spec_from_file_location("core_conftest", Path(__file__).parents[1] / "core" / "conftest.py")
    _mod = importlib.util.module_from_spec(_spec)
    sys.modules["core_conftest"] = _mod
    _spec.loader.exec_module(_mod)
core_conftest = sys.modules["core_conftest"]

_index_cache = core_conftest._index_cache
_hermetic_git = core_conftest._hermetic_git
state_root = core_conftest.state_root
tmp_path = core_conftest.tmp_path
core_conftest.export_helpers(globals())  # the helpers test modules import from conftest
_golden_git_world = core_conftest._golden_git_world
gworld = core_conftest.gworld


from fakes import FakeDeepSeek, MemoryKeyring, scripted_suites, set_up  # noqa: E402, F401  (an autouse fixture)

from daedalus.core import activity  # noqa: E402
from daedalus.terminal import obsidian  # noqa: E402


@pytest.fixture(autouse=True)
def memory_keyring(monkeypatch):
    ring = MemoryKeyring()
    previous = keyring.get_keyring()
    keyring.set_keyring(ring)
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    yield ring
    keyring.set_keyring(previous)


@pytest.fixture(autouse=True)
def no_real_obsidian(monkeypatch):
    """No test sees or launches the real Obsidian, or a real browser."""
    def refuse(argv):
        raise AssertionError(f"a test tried to run {argv!r}")

    monkeypatch.setattr(obsidian, "is_running", lambda: False)
    monkeypatch.setattr(obsidian, "run_open", refuse)
    import webbrowser

    monkeypatch.setattr(webbrowser, "open", lambda *a, **k: (_ for _ in ()).throw(AssertionError("a real browser")))


@pytest.fixture(autouse=True)
def the_test_is_mohamed():
    """What a test does itself is set-up, like Mohamed's own work. A reply or a command runs in the server's worker
    thread, which inherits none of this, so core_conftest.state_root still catches one with no agent set."""
    with activity.mohamed():
        yield


@pytest.fixture(autouse=True)
def every_server_ends_with_its_test(state_root, monkeypatch):
    """★ An orchestrator's turn that went on past its test wrote into the next one's records (commit 23.0)."""
    from web_helpers import MADE

    MADE.clear()
    yield
    for srv in MADE:
        srv.shutdown_work()
    MADE.clear()
    left = [t.name for t in threading.enumerate() if t.name.startswith("daedalus-") and t.is_alive()]
    assert not left, f"still running after the test: {left}"


@pytest.fixture
def fake() -> FakeDeepSeek:
    return FakeDeepSeek()
