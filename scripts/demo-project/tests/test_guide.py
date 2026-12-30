from pathlib import Path

import pytest

GUIDE = (Path(__file__).parents[1] / "docs/using.md").read_text("utf-8")


@pytest.mark.parametrize("part", ["Find a trip", "Read a trip", "When nothing goes any more"])
def test_the_guide_has_a_part_about(part):
    assert f"## {part}\n" in GUIDE
