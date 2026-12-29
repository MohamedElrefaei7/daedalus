"""--quick (tests/conftest.py) leaves out only what's known to be slow, and never passes for the whole suite."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SLOW = "import time\n\ndef test_slow(): time.sleep(.35)\ndef test_fast(): pass\ndef test_broken(): time.sleep(.35); assert OK\n"


@pytest.fixture
def small(tmp_path):
    """A project of its own, with this suite's options."""
    (tmp_path / "tests").mkdir()
    shutil.copy(Path(__file__).with_name("conftest.py"), tmp_path / "tests")
    (tmp_path / "pyproject.toml").write_text("[tool.pytest.ini_options]\ntestpaths = [\"tests\"]\naddopts = \"-m 'not sandbox and not model' -p no:logging\"\n"
                                             "markers = [\"sandbox: live\"]\n")
    (tmp_path / "tests/test_a.py").write_text("OK = False\n" + SLOW)

    def run(*args: str) -> str:
        env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_")}
        return subprocess.run([sys.executable, "-m", "pytest", "-v", *args], cwd=tmp_path, env=env, capture_output=True, text=True).stdout

    return tmp_path, run


def test_quick_leaves_out_what_the_last_whole_run_found_slow(small) -> None:
    """Break 1 to 4 target."""
    root, run = small
    run("-k", "slow")
    assert "no test's time is known yet" in run("--quick"), "a run of some tests counted as a whole one"
    run()
    (root / "tests/test_a.py").write_text("OK = True\n" + SLOW + "def test_new(): time.sleep(.35)\n")
    for args in ((), ("-n1",)):  # with xdist, the workers leave them out and the controller says so
        out = run("--quick", *args)
        assert "3 passed" in out and "test_slow" not in out, out
        assert "test_broken" in out and "test_new" in out, "one that didn't pass, or is new, was left out"
        assert "★ quick: 1 slow test was NOT run." in out
    out = run()
    assert "4 passed" in out and "quick:" not in out
