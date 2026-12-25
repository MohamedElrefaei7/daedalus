"""The page's JavaScript logic (token handoff, action cards, the read-only tab, the context panel's checkboxes and
filter), with `node --test`, only if Node is already installed. Nothing is installed for it: without Node, this is
skipped and says so."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

JS = Path(__file__).parent / "js"
# Every case must run: a file that stops loading early would otherwise pass. A new file needs a row here.
JS_CASES = {"agentcard": 2, "ask": 3, "boot": 4, "cards": 6, "choose": 6, "chatlines": 2, "drawer": 2, "feed": 5, "fold": 3, "frontend": 6, "decisions": 4, "items": 7, "layout": 3, "panels": 7,
            "pick": 2, "plans": 8, "questions": 2, "route": 1, "runs": 3,
            "split": 2, "targets": 2, "turn": 10, "windows": 8}


def test_every_js_file_has_a_case_count() -> None:
    assert {f.name.removesuffix(".test.mjs") for f in JS.glob("*.test.mjs")} == set(JS_CASES)


@pytest.mark.parametrize("name", sorted(JS_CASES))
def test_the_page_logic_with_node(name) -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node isn't installed, so the JS tests (token handoff, completion) didn't run")
    proc = subprocess.run([node, "--test", "--test-reporter=tap", str(JS / f"{name}.test.mjs")], capture_output=True,
                          text=True, timeout=120, cwd=Path(__file__).parents[2])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert f"# pass {JS_CASES[name]}\n" in proc.stdout and "# fail 0" in proc.stdout, proc.stdout
