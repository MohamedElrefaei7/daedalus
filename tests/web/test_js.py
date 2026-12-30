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
JS_CASES = {"agentcard": 8, "api": 4, "ask": 5, "boot": 6, "cards": 7, "careful": 6, "checkup": 3, "drawer": 3, "feed": 5, "frontend": 6, "decisions": 6, "idea": 4, "items": 11, "newagent": 4, "newproject": 4, "plans": 13, "questions": 2, "route": 1, "runs": 2,
            "split": 2, "talk": 5, "phrases": 3, "strip": 4, "rings": 3, "routes": 7, "seats": 7, "panel": 4, "targets": 2, "turn": 11, "uploads": 3, "versions": 12, "windows": 10, "wires": 4}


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
