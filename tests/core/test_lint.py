"""Lint (commit 15): one clean world that must give no findings, and one violation per check that must give exactly
that check's one finding. Lint reads, never writes; it covers hand-written notes; it's fast."""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

import pytest
from conftest import clone_tree, git, git_commit_all, git_init, make_project, make_shared, tree_hash, write_note, write_raw

from daedalus.core import lint
from daedalus.core.lifecycle import obsidian_types_json
from daedalus.core.registry import load_registry

SPEC = "# Spec\n\nThe app adds numbers.\n"
DECISION = "# Storage\n\n## Context\n\nWe need one file.\n\n## Decision\n\nSQLite.\n\n## Consequences\n\nOne file to back up.\n"
TASK = {"id": "t1", "agent": "backend", "after": [], "goal": "green", "summary": "add", "files": ["src/app.py"], "red_test": ["tests/test_app.py"],
        "done_when": "pytest -q", "max_iterations": 2, "budget_usd": 0.2}


class World:
    def __init__(self, root: Path, build: bool = True) -> None:
        self.root = root
        if build:
            self.shared = make_shared(root, real_git=True)
            self.vault = make_project(root, "alpha", real_git=True)
        else:  # already laid out under root (a clone of the session's clean world)
            self.shared, self.vault = root / "shared", root / "alpha" / "vault"
        self.repo = self.vault.parent
        self.registry_path = root / "vaults.toml"

    @property
    def registry(self):
        from conftest import write_registry

        write_registry(self.registry_path, self.shared, {"alpha": self.vault})
        return load_registry(self.registry_path)

    def lint(self, **kw):
        return lint.lint(self.registry, "alpha", **kw)


def clean_world(root: Path) -> World:
    w = World(root)
    for v in (w.shared, w.vault):
        write_raw(v, ".obsidian/types.json", obsidian_types_json().decode())
    write_raw(w.repo, "src/app.py", "def add(a, b):\n    return a + b\n")
    write_note(w.vault, "concepts/spec.md", "concept", SPEC, related=["[[app-component]]"])
    write_note(w.vault, "components/app-component.md", "component", "# App\n\nBuilt to [[spec]].\n",
               related=["[[spec]]"], code=["src/app.py"])
    write_note(w.vault, "decisions/storage.md", "decision", DECISION, related=["[[spec]]"])
    write_note(w.vault, "questions/q-storage.md", "question", "# Storage?\n\nWhich engine?\n", related=["[[spec]]"],
               options=["sqlite", "files"], answered=True)
    write_note(w.vault, "plans/app-v1.md", "plan", "# app v1\n\n## Context and non-obvious decisions\n\nSmall.\n",
               related=["[[spec]]"], spec="[[spec]]", tasks=[TASK],
               decisions=[{"category": "data_source", "choice": "SQLite", "basis": "[[storage]]"}])
    write_note(w.shared, "practices/red-first.md", "practice", "# Red first\n\nWrite the failing test first.\n",
               applies_to=["testing"])
    git_commit_all(w.repo)
    git_commit_all(w.shared)
    return w


@pytest.fixture(scope="module")
def _golden_clean(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("lint-golden") / "w"
    clean_world(root)
    return root


@pytest.fixture
def world(tmp_path, _golden_clean) -> World:
    """The clean world, built once per module and cloned per test."""
    clone_tree(_golden_clean, tmp_path / "w")
    return World(tmp_path / "w", build=False)


def checks(found) -> list[tuple[str, str]]:
    return [(f.check, f.severity) for f in found]


def test_a_clean_world_has_no_findings(world) -> None:
    """Break 6 target: no false positives on a correct vault."""
    assert world.lint() == []


# One violation per check ---------------------------------------------------------------------------------

def _raw_note(vault: Path, rel: str, fm_lines: list[str], body: str) -> None:
    write_raw(vault, rel, "---\n" + "\n".join(fm_lines) + "\n---\n\n" + body)


BASE = ['type: concept', 'status: accepted', 'created: "2026-11-25"', 'related: ["[[spec]]"]', 'shared_refs: []',
        'project_refs: []', 'source: human']


def v_link_dangling(w):
    write_note(w.vault, "concepts/extra.md", "concept", "# Extra\n\nSee [[nowhere]].\n", related=["[[spec]]"])


def v_link_ambiguous(w):
    write_note(w.vault, "concepts/dup.md", "concept", "# Dup\n", related=["[[spec]]"])
    write_note(w.vault, "experiments/dup.md", "experiment", "# Dup\n", related=["[[spec]]"])
    write_note(w.vault, "concepts/extra.md", "concept", "# Extra\n\nSee [[dup]].\n", related=["[[spec]]"])


def v_link_root(w):
    write_note(w.vault, "concepts/extra.md", "concept", "# Extra\n\nSee [[CONTEXT]].\n", related=["[[spec]]"])


def v_fm_list(w):
    _raw_note(w.vault, "concepts/extra.md", [*BASE[:3], 'related: "[[spec]]"', *BASE[4:]], "# Extra\n")


def v_fm_required(w):
    _raw_note(w.vault, "concepts/extra.md", BASE[:-1], "# Extra\n")  # no source


def v_fm_value(w):
    _raw_note(w.vault, "concepts/extra.md", [BASE[0], "status: done", *BASE[2:]], "# Extra\n")


def v_name_question(w):
    write_note(w.vault, "questions/engine.md", "question", "# Engine?\n", related=["[[spec]]"], options=["a", "b"],
               answered=False)


def v_name_plan(w):
    p = w.vault / "plans/app-v1.md"
    p.write_text(p.read_text().replace("# app v1", "# app version one"))


def v_precedent(w):
    p = w.vault / "decisions/storage.md"
    p.write_text(p.read_text().replace("status: accepted", "status: proposed"))


def v_code_forbidden(w):
    write_note(w.vault, "components/vault-reader.md", "component", "# Reader\n", related=["[[spec]]"],
               code=["vault/AGENTS.md"])


def v_code_dangling(w):
    write_note(w.vault, "components/later.md", "component", "# Later\n", related=["[[spec]]"], code=["src/later.py"])


def v_section_empty(w):
    write_note(w.vault, "decisions/cache.md", "decision", DECISION.replace("One file to back up.\n", ""),
               related=["[[spec]]"])


def v_types_json(w):
    types = json.loads(obsidian_types_json())
    del types["types"]["code"]
    write_raw(w.vault, ".obsidian/types.json", json.dumps(types, indent=2))


def v_template_drift(w):
    p = w.vault / "templates/concept.md"
    p.write_text(p.read_text() + "\n## My own section\n")


def v_vault_shape(w):
    os.symlink(w.repo / "src/app.py", w.vault / "inbox/app-link.py")


def v_note_stray(w):
    write_raw(w.vault, "blank.md", "")  # what Obsidian leaves when a click on a link that leads nowhere makes it
    write_note(w.vault, "concepts/extra.md", "concept", "# Extra\n\nSee [[blank]].\n", related=["[[spec]]"])


def v_role(w):
    note = w.vault / "agents/backend.md"
    note.write_text(note.read_text().replace('owns: ["src/**"]', 'owns: ["../elsewhere/**"]'))


VIOLATIONS = {
    "role": v_role,
    "link-dangling": v_link_dangling, "link-ambiguous": v_link_ambiguous, "link-root": v_link_root,
    "fm-list": v_fm_list, "fm-required": v_fm_required, "fm-value": v_fm_value, "name-question": v_name_question,
    "name-plan": v_name_plan, "precedent": v_precedent, "code-forbidden": v_code_forbidden,
    "code-dangling": v_code_dangling, "section-empty": v_section_empty, "types-json": v_types_json,
    "template-drift": v_template_drift, "vault-shape": v_vault_shape, "note-stray": v_note_stray,
}


def test_every_check_has_a_violation_fixture() -> None:
    assert sorted(VIOLATIONS) == sorted(lint.CHECKS)


@pytest.mark.parametrize("check_id", list(VIOLATIONS))
def test_each_check_finds_its_one_violation(check_id, world) -> None:
    """Break 1 target: disable a check, and its fixture finds nothing."""
    VIOLATIONS[check_id](world)
    found = world.lint()
    assert [f.check for f in found] == [check_id], [(f.check, f.path, f.message) for f in found]
    f = found[0]
    assert f.severity == lint.CHECKS[check_id][0] and f.message and f.fix and f.vault == "alpha"


def test_an_agent_with_a_task_and_nothing_to_run_is_an_error(world) -> None:
    """Commit 23.0: its done_when is a command, so it could never finish. An agent no plan gives work to is fine."""
    note, plan = world.vault / "agents/backend.md", world.vault / "plans/app-v1.md"
    note.write_text(re.sub(r"can_run: .*", "can_run: []", note.read_text()))
    (f,) = world.lint()
    assert (f.check, f.severity) == ("role", "error") and "can_run is empty, and app-v1 gives backend a task" in f.message
    plan.write_text(plan.read_text().replace("agent: backend", "agent: tests").replace('"agent": "backend"', '"agent": "tests"'))
    assert world.lint() == [], "no task needs it to run anything"


# The guarantees ------------------------------------------------------------------------------------------

def test_lint_never_writes(world) -> None:
    """Break 3 target: every file in the vaults and the checkout is digested before and after, with every
    violation in place."""
    extra = world.vault / "concepts/extra.md"
    for n, violate in enumerate(VIOLATIONS.values()):
        violate(world)
        if extra.exists():  # several violations write this one file: keep each under its own name
            extra.rename(world.vault / f"concepts/extra-{n}.md")
    before = (tree_hash(world.repo), tree_hash(world.shared))
    found = world.lint()
    assert {f.check for f in found} == set(VIOLATIONS), "every violation is in place, each found"
    assert (tree_hash(world.repo), tree_hash(world.shared)) == before


def test_hand_written_notes_are_linted(world) -> None:
    """Break 4 target: a note Mohamed wrote in Obsidian and committed by hand (no Daedalus-Change trailer) is
    linted like one that came through a proposal."""
    write_note(world.vault, "concepts/by-hand.md", "concept", "# By hand\n\nSee [[not-written-yet]].\n",
               related=["[[spec]]"])
    git(world.repo, "add", "-A")
    git(world.repo, "commit", "-q", "-m", "a note written in Obsidian")
    found = world.lint()
    assert [(f.check, f.path) for f in found] == [("link-dangling", "concepts/by-hand.md")]


def test_an_extra_obsidian_property_is_info_not_an_error(world) -> None:
    """Break 2 target: types.json isn't byte-exact; Obsidian rewrites it whenever a property is added."""
    types = json.loads(obsidian_types_json())
    types["types"] = {"aliases": "aliases", "tags": "tags", **types["types"], "mood": "text"}
    write_raw(world.vault, ".obsidian/types.json", json.dumps(types))  # reordered, not indented: still fine
    found = world.lint()
    assert checks(found) == [("types-json", "info")] and "aliases, mood, tags" in found[0].message


def test_notes_on_the_secrets_list_are_linted_too(world) -> None:
    write_note(world.vault, "concepts/api-secret-notes.md", "concept", "# Notes\n\nSee [[gone]].\n",
               related=["[[spec]]"])
    assert [(f.check, f.path) for f in world.lint()] == [("link-dangling", "concepts/api-secret-notes.md")]


def test_findings_carry_lines_and_the_shared_vault_is_linted(world) -> None:
    write_note(world.shared, "practices/second.md", "practice", "# Second\n\nAfter [[red-first]] and [[missing]].\n",
               applies_to=["testing"])
    (f,) = world.lint()
    text = (world.shared / "practices/second.md").read_text().splitlines()
    line = next(i for i, ln in enumerate(text, 1) if "[[missing]]" in ln)
    assert (f.vault, f.path, f.check, f.line) == ("shared", "practices/second.md", "link-dangling", line)


def test_lint_is_fast_over_a_thousand_notes(world) -> None:
    for i in range(1000):
        write_note(world.vault, f"concepts/n{i:04d}.md", "concept",
                   f"# Note {i}\n\nAfter [[n{(i + 1) % 1000:04d}]] and [[spec]].\n", related=["[[spec]]"])
    t0 = time.perf_counter()
    found = world.lint()
    elapsed = time.perf_counter() - t0
    assert found == [] and elapsed < 3.0, f"{elapsed:.2f}s"


def test_lint_all_covers_every_project_once_and_the_shared_vault(world) -> None:
    beta = make_project(world.root, "beta", real_git=False)
    write_raw(beta, ".obsidian/types.json", obsidian_types_json().decode())
    write_note(beta, "concepts/b.md", "concept", "# B\n\n[[nowhere]]\n", related=["[[b]]"])
    from conftest import write_registry

    write_registry(world.registry_path, world.shared, {"alpha": world.vault, "beta": beta})
    found = lint.lint(load_registry(world.registry_path), None, everything=True)
    assert [(f.vault, f.check) for f in found] == [("beta", "link-dangling")]


__all__ = ["git_init"]


# The CLI -------------------------------------------------------------------------------------------------

def _cli(world, *args):
    from daedalus.lint_cli import main

    lines: list[str] = []
    world.registry  # writes the registry file
    code = main([*args, "--registry", str(world.registry_path)], out=lines.append)
    return code, "\n".join(lines)


def test_the_cli_exits_1_with_errors_and_0_without(world) -> None:
    """Break 5 target."""
    code, out = _cli(world, "alpha")
    assert code == 0 and "0 errors, 0 warnings, 0 info · lint only reads: nothing was written" in out
    v_section_empty(world)  # a warning only: still 0
    code, out = _cli(world, "alpha")
    assert code == 0 and out.startswith("warnings (1)")
    v_link_dangling(world)
    code, out = _cli(world, "alpha")
    assert code == 1
    assert out.index("errors (1)") < out.index("warnings (1)"), "grouped by severity, errors first"
    assert "  alpha:concepts/extra.md\n" in out and "link-dangling  [[nowhere]] in the body resolves to no note in its scope" in out
    code, out = _cli(world, "alpha", "--json")
    data = json.loads(out)
    assert code == 1 and [f["check"] for f in data["findings"]] == ["link-dangling", "section-empty"]
    assert data["summary"] == "1 error, 1 warning, 0 info"
    code, out = _cli(world, "--all")
    assert code == 1 and "1 error, 1 warning" in out
    assert _cli(world, "nope")[0] == 2


def test_daedalus_lint_is_routed_from_the_main_command(world, monkeypatch) -> None:
    from daedalus import lint_cli
    from daedalus.terminal import repl

    seen = []
    monkeypatch.setattr(lint_cli, "main", lambda argv: seen.append(argv) or 0)
    assert repl.main(["lint", "--all", "--json"]) == 0 and seen == [["--all", "--json"]]


def test_a_link_into_another_vault_says_where_the_note_is(world) -> None:
    """Found in the live run: scratch2 notes linked shared practices from the body and related."""
    write_note(world.vault, "concepts/extra.md", "concept", "# Extra\n\nFollow [[red-first]].\n", related=["[[spec]]"])
    (f,) = world.lint()
    assert f.check == "link-dangling" and "in its scope" in f.message
    assert f.fix == 'it\'s shared:practices/red-first.md, which the body can\'t reach: link it from shared_refs instead ("[[red-first]]")'


def test_an_empty_stub_that_hides_a_dangling_link_is_found(world) -> None:
    """Found in the live run: clicking [[red-test-first]] in Obsidian made an empty red-test-first.md at the vault's
    root, the dangling link then resolved to it, and lint went quiet about it. The stub itself is an error, and says
    how many links it hides."""
    write_note(world.vault, "concepts/extra.md", "concept", "# Extra\n\nFollow [[red-first]].\n", related=["[[spec]]"])
    write_raw(world.vault, "red-first.md", "")
    (f,) = world.lint()
    assert (f.check, f.severity, f.path) == ("note-stray", "error", "red-first.md")
    assert f.message == "the note is empty; 1 link resolves to it" and "links it was hiding" in f.fix
    (world.vault / "red-first.md").unlink()
    assert [f.check for f in world.lint()] == ["link-dangling"]


def test_an_empty_note_is_an_error_only_when_a_link_resolves_to_it(world) -> None:
    """16.0: empty (zero bytes, or whitespace only) and linked is an error; empty and unlinked a warning; a written
    note at the root a warning."""
    write_raw(world.vault, "concepts/blank.md", " \n\n")
    write_raw(world.vault, "concepts/hidden.md", "")
    write_note(world.vault, "concepts/extra.md", "concept", "# Extra\n\nSee [[hidden]].\n", related=["[[spec]]"])
    write_note(world.vault, "loose.md", "concept", "# Loose\n", related=["[[spec]]"])
    found = sorted((f.path, f.check, f.severity) for f in world.lint())
    assert found == [("concepts/blank.md", "note-stray", "warning"), ("concepts/hidden.md", "note-stray", "error"),
                     ("loose.md", "note-stray", "warning")]


def test_a_note_started_from_a_template_is_not_stray(world) -> None:
    """16.0 bite: a note with only frontmatter (a template just started, its body still empty) is a note, not a
    stray: only zero bytes or whitespace is empty."""
    write_raw(world.vault, "concepts/started.md",
              "---\ntype: concept\nstatus: draft\ncreated: \"2026-12-08\"\nrelated: [\"[[spec]]\"]\nshared_refs: []\n"
              "project_refs: []\nsource: human\n---\n")
    write_raw(world.vault, "started-at-root.md", "---\ntype: concept\n---\n\n")
    found = [(f.path, f.check, f.severity) for f in world.lint() if f.check == "note-stray"]
    assert found == [("started-at-root.md", "note-stray", "warning")], found
    assert "outside every folder" in next(f.message for f in world.lint() if f.path == "started-at-root.md")


def test_link_root_and_note_stray_read_one_list_of_root_files(world, monkeypatch) -> None:
    """16.0 bite: one constant (schema.ROOT_FILES). A file added to it is a link-root target and no longer a stray
    root note, in the same run; a check with its own list would disagree."""
    from daedalus.core import schema

    write_raw(world.vault, "GUIDE.md", "# The vault's guide\n")
    write_note(world.vault, "concepts/uses-guide.md", "concept", "# Uses\n\nSee [[GUIDE]].\n", related=["[[spec]]"])
    before = sorted((f.check, f.path) for f in world.lint())
    assert before == [("note-stray", "GUIDE.md")], "not a root file yet: a stray root note, and a fine link"
    monkeypatch.setattr(schema, "ROOT_FILES", (*schema.ROOT_FILES, "GUIDE.md"))
    after = sorted((f.check, f.path) for f in world.lint())
    assert after == [("link-root", "concepts/uses-guide.md")], after


def test_a_stringified_code_list_is_fm_list(world) -> None:
    """16.0: code is one of lint's list keys, so code: "src/app.py" (what Obsidian writes for a Text property) is
    fm-list, like any other list key."""
    _raw_note(world.vault, "components/strung.md", ["type: component", *BASE[1:], 'code: "src/app.py"'], "# Strung\n")
    _raw_note(world.vault, "components/typed-in.md", ["type: component", *BASE[1:], 'code: ["[\\"src/app.py\\"]"]'],
              "# Typed in\n")
    found = sorted((f.check, f.path) for f in world.lint() if f.check == "fm-list")
    assert found == [("fm-list", "components/strung.md"), ("fm-list", "components/typed-in.md")], found
    from daedalus.core import schema

    assert "code" in schema.LIST_KEYS


def test_a_plan_with_its_own_title_has_it_as_its_h1(world) -> None:
    """Commit 16c: approval writes a plan's title as its H1, so lint takes that as the plan's name; a plan from
    before 16c (no title in its frontmatter) keeps "# <slug> v<N>"."""
    p = world.vault / "plans/app-v1.md"
    old = p.read_text()
    p.write_text(old.replace("source:", "title: Ship the app\nsummary: The app ships.\nsource:", 1)
                 .replace("# app v1", "# Ship the app"))
    assert world.lint() == []
    p.write_text(old.replace("source:", "title: Ship the app\nsummary: The app ships.\nsource:", 1))
    (f,) = world.lint()
    assert (f.check, f.message) == ("name-plan", "the title is '# app v1', not '# Ship the app'")


def test_a_plan_from_his_own_words_needs_no_spec(world) -> None:
    """★ Writing one never asks for a spec, so lint doesn't either. (It did after 23e, and the message got approved plans edited.)"""
    plan = [*BASE, "title: A calculator", "summary: You can add.", "decisions: []", "tasks: []"]
    _raw_note(world.vault, "plans/calc-v1.md", [("type: plan" if x.startswith("type:") else x) for x in [*plan, "asked: [Make a calculator]"]], "# Calc\n")
    _raw_note(world.vault, "plans/other-v1.md", [("type: plan" if x.startswith("type:") else x) for x in plan], "# Other\n")
    found = [f for f in world.lint() if f.check == "fm-required"]
    assert [f.path for f in found] == ["plans/other-v1.md"] and "spec" in found[0].message, "with neither, it's still said"
