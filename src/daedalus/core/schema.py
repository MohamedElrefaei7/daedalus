"""The frontmatter schema: the single source of truth for note structure.

The schema blocks in docs/spec/vaults.md and in both AGENTS.md templates document this
dict, and tests/test_templates.py fails if they drift apart. The same dict
validates the templates (tests/test_templates.py) and live notes
(daedalus.core.notes), so the two can't disagree.
"""

from __future__ import annotations

SCHEMA = {
    "base": ["type", "status", "created", "related", "shared_refs", "project_refs", "source"],
    "extra": {
        "component": ["code"],
        "goal": ["done_when", "max_iterations", "budget_usd", "checkin_every", "protected"],
        "question": ["options", "answered"],
        "plan": ["spec", "decisions", "tasks"],
        "practice": ["applies_to"],
        "lesson": ["applies_to"],
        "agent": ["name", "specialty", "owns", "can_run"],
    },
    # An agent's note (commit 18b) describes the agent, not knowledge: it needs no links out of the project.
    "optional": {"agent": ["shared_refs", "project_refs"]},
    "enums": {
        "status": ["draft", "proposed", "accepted", "superseded"],
        "source": ["human", "deepseek", "claude"],
    },
    # Where a type's values differ from the ones above.
    "enums_of": {"agent": {"status": ["active", "paused"], "source": ["human"]}},
}

# Design choices that need precedent (an accepted decision or shared practice) or the human's answer.
# Every AGENTS.md names exactly these in its "Design choices" section; tests/test_templates.py checks.
DESIGN_CATEGORIES = ("schema", "dependency", "interface", "data_source")
# ★ And one that's a plan's alone (commit 26c): anything someone using the project would notice, such as a rule, a number, wording, a name, a look, what's
# saved about people, or what costs money. It's his even when it's small, so no agent is told it could settle one.
PRODUCT = "product"
PLAN_CATEGORIES = (*DESIGN_CATEGORIES, PRODUCT)

# The frontmatter /add writes on a source note, in this order. sources/ is exempt from the typed schema
# (a source is a converted document, not a note an agent writes), but ingest must write exactly these keys.
SOURCE_KEYS = ("title", "original_name", "original_sha256", "original_bytes", "converter", "added", "source")

# The files at a vault's root that describe it and aren't notes: never a link target (the link rule, lint's
# link-root), and never a stray note (lint's note-stray). One list, read by all of them (commit 16.0).
# PLAYBOOK.md (commit 16a) is only in the shared vault: how DeepSeek works for Mohamed in the browser chat.
IDEA = "Your idea.md"  # ★ what he wants the project to be, exactly as he wrote it: no frontmatter, and nobody else's to write (commit 26b)
ROOT_FILES = ("AGENTS.md", "CONTEXT.md", "PLAYBOOK.md", IDEA)

# Frontmatter keys that hold lists of quoted wikilinks.
LINK_KEYS = ("related", "shared_refs", "project_refs")
# Every list-valued key: each must be a YAML list, never a string (Obsidian writes a Text property as one).
LIST_KEYS = LINK_KEYS + ("protected", "code", "options", "applies_to", "owns", "can_run", "decisions",
                         "tasks")
# Lists whose items are strings (decisions and tasks hold mappings).
STRING_LIST_KEYS = LINK_KEYS + ("protected", "code", "options", "applies_to", "owns", "can_run")

# Folders whose notes are schema-validated, and the type each one holds.
# Every other location (root files, inbox/, logs/, sources/, ...) is not.
PROJECT_TYPED_FOLDERS = {
    "decisions": "decision",
    "components": "component",
    "experiments": "experiment",
    "concepts": "concept",
    "goals": "goal",
    "questions": "question",
    "plans": "plan",
    "agents": "agent",
}
SHARED_TYPED_FOLDERS = {
    "practices": "practice",
    "lessons": "lesson",
}


def spared(key: str, frontmatter: dict) -> bool:
    """★ A plan made from Mohamed's own words has them as ``asked``, and needs no spec note (commit 23e). Asked wherever a note's
    required keys are checked, so writing a plan and lint can't disagree about it."""
    return key == "spec" and "asked" in frontmatter


def required_keys(note_type: str) -> list[str]:
    """Base keys plus the extra keys for ``note_type``."""
    optional = SCHEMA["optional"].get(note_type, [])
    return [k for k in SCHEMA["base"] if k not in optional] + SCHEMA["extra"].get(note_type, [])


def enums(note_type: str) -> dict[str, list[str]]:
    """Each enum key's values for ``note_type``."""
    return SCHEMA["enums"] | SCHEMA["enums_of"].get(note_type, {})
