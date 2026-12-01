"""Fixtures for the browser tests (commit 14a): the core world and the terminal's fake DeepSeek, reused.

FastAPI's TestClient drives HTTP and the WebSocket; no browser is installed or automated.
"""

from __future__ import annotations

import importlib.util
import sys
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
_golden_git_world = core_conftest._golden_git_world
gworld = core_conftest.gworld

DROP = core_conftest.DROP
TEMPLATES = core_conftest.TEMPLATES
frontmatter = core_conftest.frontmatter
note_text = core_conftest.note_text
write_note = core_conftest.write_note
write_raw = core_conftest.write_raw
git = core_conftest.git
git_commit_all = core_conftest.git_commit_all
make_project = core_conftest.make_project
write_registry = core_conftest.write_registry
head = core_conftest.head

from fakes import FakeDeepSeek, MemoryKeyring  # noqa: E402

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


@pytest.fixture
def fake() -> FakeDeepSeek:
    return FakeDeepSeek()
