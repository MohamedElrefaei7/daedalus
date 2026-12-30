"""CLAUDE.md is read in full by every session, so it stays short, and the detail in docs/spec/ can always be found (commit 22e)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
CLAUDE, SPEC = REPO / "CLAUDE.md", REPO / "docs/spec"
DOCS = [CLAUDE, REPO / "AGENTS.md", REPO / "docs/short-version.md", *sorted(SPEC.glob("*.md"))]
MAX_BYTES = 25_000


def text_of(path: Path) -> str:
    return re.sub(r"(?ms)^ *```.*?^ *```$", "", path.read_text(encoding="utf-8"))  # a # in a code block isn't a heading


def headings(path: Path) -> list[str]:
    return re.findall(r"(?m)^#{1,6} (.+)$", text_of(path))


def anchor(heading: str) -> str:
    return re.sub(r"[^\w\- ]", "", heading.lower()).replace(" ", "-")


def links(path: Path) -> list[str]:
    return [t for t in re.findall(r"\]\(([^)\s]+)\)", re.sub(r"`[^`\n]*`", "", text_of(path))) if not re.match(r"[a-z]+:", t)]


def test_claude_md_stays_short() -> None:
    size = CLAUDE.stat().st_size
    assert size < MAX_BYTES, f"CLAUDE.md is {size:,} bytes; put the detail in docs/spec/"


@pytest.mark.parametrize("path", DOCS, ids=lambda p: str(p.relative_to(REPO)))
def test_every_link_leads_somewhere(path: Path) -> None:
    for link in links(path):
        file, _, name = link.partition("#")
        target = (path.parent / file).resolve() if file else path
        assert target.exists(), f"{path.name}: {link} leads nowhere"
        assert not name or name in map(anchor, headings(target)), f"{path.name}: {link}: there's no such section"


def test_every_topic_is_named_in_claude_md_and_every_section_once_in_the_table() -> None:
    topics = [p for p in sorted(SPEC.glob("*.md")) if p.name != "README.md"]
    named = {link.partition("#")[0] for link in links(CLAUDE)}
    assert len(topics) == 18 and {f"docs/spec/{p.name}" for p in topics} <= named, "a topic nobody is told to read"
    sections = [(p.name, h) for p in topics for h in re.findall(r"(?m)^## (.+)$", text_of(p))]
    assert len({h for _, h in sections}) == len(sections), "a section is in two files"
    rows = [r for r in links(SPEC / "README.md") if "#" in r and not r.startswith("..")]
    assert sorted(rows) == sorted(f"{name}#{anchor(h)}" for name, h in sections), "the table isn't what's in the files"
