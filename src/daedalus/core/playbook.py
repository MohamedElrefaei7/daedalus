"""PLAYBOOK.md (commit 16a): how DeepSeek works for Mohamed in the browser chat, in his own words.

It lives at the shared vault's root, beside AGENTS.md, so Mohamed edits it in Obsidian like any note; it's one of
the root files (``schema.ROOT_FILES``): never a link target, never a stray note. A shared vault without one is
seeded from the package template (``templates/shared-vault/PLAYBOOK.md``) in one path-limited commit.

The browser chat's system prompt carries it in full, in a stable block right after the shared AGENTS.md. ★ It's
capped at ``MAX_CHARS``. A longer playbook is never cut silently: the prompt keeps the head and says, in the
block itself, how much was left out, and the browser shows Mohamed a warning (``warning``).
"""

from __future__ import annotations

import os
from pathlib import Path

from .lifecycle import TEMPLATES
from .registry import Registry
from .vaultio import commit_path, git, write_lock

NAME = "PLAYBOOK.md"
MAX_CHARS = 8_000
TEMPLATE = TEMPLATES / "shared-vault" / NAME
SEED_MESSAGE = "daedalus: seed PLAYBOOK.md from the package template"


def path(registry: Registry) -> Path:
    return registry.shared / NAME


def template_text() -> str:
    return TEMPLATE.read_text("utf-8")


def seed(registry: Registry) -> str | None:
    """Write the template to the shared vault's root and commit exactly that file, if there's no playbook yet.
    Returns the commit's sha, or None when there was one already. An existing playbook is never touched."""
    target = path(registry)
    if os.path.lexists(target):
        return None
    with write_lock():
        if os.path.lexists(target):
            return None
        repo = Path(git(registry.shared, "rev-parse", "--show-toplevel").strip())
        target.write_text(template_text(), "utf-8")
        try:
            return commit_path(repo, os.path.relpath(target, repo), [SEED_MESSAGE], add=True)
        except BaseException:
            target.unlink(missing_ok=True)
            raise


def read(registry: Registry) -> str | None:
    p = path(registry)
    try:
        return p.read_text("utf-8") if p.is_file() and not p.is_symlink() else None
    except (OSError, UnicodeDecodeError):
        return None


def block(registry: Registry) -> str:
    """The prompt block: the whole playbook, or its head and a line saying exactly what was left out."""
    text = read(registry)
    if text is None:
        return f"# Playbook (shared vault: {NAME})\n\n(no {NAME} in the shared vault)"
    text = text.strip()
    if len(text) > MAX_CHARS:
        text = (text[:MAX_CHARS] + f"\n\n[{NAME} is {len(text):,} characters, over its {MAX_CHARS:,}-character cap: "
                f"the last {len(text) - MAX_CHARS:,} are left out of this prompt. Mohamed sees a warning.]")
    return f"# Playbook (shared vault: {NAME})\n\n{text}"


def warning(registry: Registry) -> str | None:
    """What the browser shows when the playbook is over the cap; None when it fits."""
    text = read(registry)
    if text is None or len(text.strip()) <= MAX_CHARS:
        return None
    n = len(text.strip())
    return (f"{NAME} is {n:,} characters, over its {MAX_CHARS:,}-character cap: DeepSeek sees the first "
            f"{MAX_CHARS:,} and is told the last {n - MAX_CHARS:,} are left out. Shorten it in Obsidian.")
