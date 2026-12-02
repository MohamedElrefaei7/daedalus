"""The page's JavaScript logic (token handoff, completion, the read-only tab, the context panel's checkboxes and
filter), with `node --test`, only if Node is already installed. Nothing is installed for it: without Node, this is
skipped and says so."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

JS_TESTS = [Path(__file__).parent / "js" / "frontend.test.mjs", Path(__file__).parent / "js" / "panels.test.mjs"]
JS_CASES = 15  # every case must run: a file that stops loading early would otherwise pass


def test_the_page_logic_with_node() -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node isn't installed, so the JS tests (token handoff, completion) didn't run")
    proc = subprocess.run([node, "--test", "--test-reporter=tap", *map(str, JS_TESTS)], capture_output=True, text=True,
                          timeout=120, cwd=Path(__file__).parents[2])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert f"# pass {JS_CASES}" in proc.stdout and "# fail 0" in proc.stdout, proc.stdout
