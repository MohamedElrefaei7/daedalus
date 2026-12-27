"""Fixtures for the terminal tests; the helpers they use live in fakes.py.

No test reaches the network: every DeepSeek client is built on
httpx2.MockTransport (openai 3.x uses httpx2), and FakeDeepSeek records every
request it receives. The core fixtures are reused as in tests/mcp.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import keyring
import pytest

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

from daedalus.terminal import obsidian  # noqa: E402
from daedalus.terminal.config import Config  # noqa: E402


@pytest.fixture(autouse=True)
def memory_keyring(monkeypatch):
    """Never touch the real Keychain, and start with no key anywhere."""
    previous = keyring.get_keyring()
    ring = MemoryKeyring()
    keyring.set_keyring(ring)
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    yield ring
    keyring.set_keyring(previous)


@pytest.fixture(autouse=True)
def no_real_obsidian(monkeypatch):
    """No test sees or launches the real Obsidian: it's "not running", and `open` refuses to run."""
    def refuse(argv):
        raise AssertionError(f"a test tried to run {argv!r}")

    monkeypatch.setattr(obsidian, "is_running", lambda: False)
    monkeypatch.setattr(obsidian, "run_open", refuse)


@pytest.fixture
def fake() -> FakeDeepSeek:
    return FakeDeepSeek()


@pytest.fixture
def cfg() -> Config:
    return Config()
