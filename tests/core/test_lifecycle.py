"""/new: create a project vault from the template, commit it, register it; roll back on any failure."""

from __future__ import annotations

import os
import shutil

import pytest
from conftest import git, git_init, head, staged, write_raw

from daedalus.core import lifecycle
from daedalus.core import registry as registry_mod
from daedalus.core.lifecycle import INIT_MESSAGE, LifecycleError, new_project, template_files
from daedalus.core.registry import load_registry


@pytest.fixture
def proj(tmp_path, _golden_git_world):
    """A fresh project repo with one commit, plus unrelated staged and modified work."""
    w = staged(tmp_path / "w", "delta", _delta)
    w.extra["repo"] = w.root / "delta"
    return w


def _delta(w) -> None:
    repo = w.root / "delta"
    repo.mkdir()
    git_init(repo)
    write_raw(repo, "README.md", "# delta\n")
    write_raw(repo, "notes.txt", "v1\n")
    git(repo, "add", "README.md", "notes.txt")
    git(repo, "commit", "-q", "-m", "first")
    write_raw(repo, "staged.txt", "staged, not committed\n")
    git(repo, "add", "staged.txt")
    write_raw(repo, "notes.txt", "v2, modified and unstaged\n")


def status(repo) -> str:
    return git(repo, "status", "--porcelain=v1", "--untracked-files=all")


def snapshot(w):
    repo = w.extra["repo"]
    return {"head": head(repo), "status": status(repo), "registry": w.registry_path.read_bytes(),
            "vault": os.path.lexists(repo / "vault")}


# Refusals --------------------------------------------------------------------------------

def test_name_collision_refused(proj) -> None:
    before = snapshot(proj)
    with pytest.raises(LifecycleError, match="already registered"):
        new_project("beta", proj.extra["repo"], proj.registry_path)
    assert snapshot(proj) == before


def test_bad_names_refused(proj) -> None:
    for bad in ("shared", "has space", "-dash", ""):
        with pytest.raises(LifecycleError):
            new_project(bad, proj.extra["repo"], proj.registry_path)


def test_non_repo_refused(proj, tmp_path) -> None:
    plain = tmp_path / "plain"
    plain.mkdir()
    with pytest.raises(LifecycleError, match="not a git repo"):
        new_project("plain", plain, proj.registry_path)
    with pytest.raises(LifecycleError, match="not a folder"):
        new_project("plain", tmp_path / "missing", proj.registry_path)
    sub = proj.extra["repo"] / "sub"
    sub.mkdir()
    with pytest.raises(LifecycleError, match="top-level"):
        new_project("sub", sub, proj.registry_path)
    assert not (plain / "vault").exists()


def test_repo_with_obsidian_at_root_refused_with_commit_1_message(proj) -> None:
    repo = proj.extra["repo"]
    (repo / ".obsidian").mkdir()
    with pytest.raises(LifecycleError) as exc:
        new_project("delta", repo, proj.registry_path)
    assert "was opened as an Obsidian vault by mistake" in str(exc.value)
    assert f"open {repo / 'vault'} instead" in str(exc.value)
    assert not (repo / "vault").exists()


def test_non_empty_vault_refused(proj) -> None:
    repo = proj.extra["repo"]
    write_raw(repo, "vault/mine.md", "my notes\n")
    before = snapshot(proj)
    with pytest.raises(LifecycleError, match="isn't empty"):
        new_project("delta", repo, proj.registry_path)
    assert snapshot(proj) == before
    assert (repo / "vault" / "mine.md").read_text() == "my notes\n"


# Success ----------------------------------------------------------------------------------

def test_success_commits_exactly_the_template_and_leaves_your_work_alone(proj) -> None:
    repo = proj.extra["repo"]
    base = head(repo)
    made = new_project("delta", repo, proj.registry_path)

    want = sorted([*(f"vault/{f}" for f in template_files()), "vault/.obsidian/types.json", ".gitignore"])
    assert list(made.files) == want
    assert git(repo, "show", "--name-only", "--format=", "HEAD").split() == want
    assert git(repo, "log", "-1", "--format=%s").strip() == INIT_MESSAGE
    assert git(repo, "rev-parse", "HEAD~1").strip() == base
    # Your staged file is still staged and not in the commit; your modified file is still modified.
    assert "A  staged.txt" in status(repo).splitlines()
    assert " M notes.txt" in status(repo).splitlines()
    assert (repo / "notes.txt").read_text() == "v2, modified and unstaged\n"
    assert load_registry(proj.registry_path).projects["delta"] == repo / "vault"
    assert "Open folder as vault" in made.instructions() and str(repo / "vault") in made.instructions()


# Byte for byte as Obsidian serializes it: JSON.stringify(data, null, 2), so 2-space indent, no trailing newline.
OBSIDIAN_TYPES_BYTES = (
    b'{\n'
    b'  "types": {\n'
    b'    "created": "date",\n'
    b'    "related": "multitext",\n'
    b'    "shared_refs": "multitext",\n'
    b'    "project_refs": "multitext",\n'
    b'    "protected": "multitext",\n'
    b'    "code": "multitext",\n'
    b'    "options": "multitext",\n'
    b'    "applies_to": "multitext",\n'
    b'    "owns": "multitext",\n'
    b'    "can_run": "multitext"\n'
    b'  }\n'
    b'}'
)


def test_the_vault_gets_obsidian_property_types_in_the_init_commit(proj) -> None:
    import subprocess

    repo = proj.extra["repo"]
    made = new_project("delta", repo, proj.registry_path)
    assert (repo / "vault" / ".obsidian" / "types.json").read_bytes() == OBSIDIAN_TYPES_BYTES
    committed = subprocess.run(["git", "-C", str(repo), "show", "HEAD:vault/.obsidian/types.json"],
                               capture_output=True, check=True).stdout
    assert committed == OBSIDIAN_TYPES_BYTES
    steps = made.instructions()
    assert "Property type → Date" not in steps and "Make `created` a Date" not in steps
    assert "Turn on Templates".lower() in steps.lower() and "types.json" in steps


def test_types_json_pins_code_as_a_list_in_new_vaults_and_every_live_one() -> None:
    """Commit 13 D (break 10 target, with the byte-exact test above): `code` is a List (multitext), so a note's
    code: property is a list chip in Obsidian. /new writes it byte for byte, and every live vault agrees."""
    import json
    from pathlib import Path

    from daedalus.core.registry import RegistryError

    assert b'    "code": "multitext",\n' in OBSIDIAN_TYPES_BYTES
    assert lifecycle.obsidian_types_json() == OBSIDIAN_TYPES_BYTES
    try:
        reg = load_registry(Path("~/.config/daedalus/vaults.toml").expanduser())
    except (RegistryError, OSError):
        return  # no live vaults on this machine
    for vault in [reg.shared, *reg.projects.values()]:
        path = vault / ".obsidian" / "types.json"
        if path.is_file():
            types = json.loads(path.read_text())["types"]
            assert {k: types.get(k) for k in lifecycle.OBSIDIAN_TYPES} == lifecycle.OBSIDIAN_TYPES, path


def test_empty_vault_folder_is_fine(proj) -> None:
    (proj.extra["repo"] / "vault").mkdir()
    new_project("delta", proj.extra["repo"], proj.registry_path)


def test_first_commit_in_an_empty_repo(proj, tmp_path) -> None:
    repo = tmp_path / "fresh"
    repo.mkdir()
    git_init(repo)
    made = new_project("fresh", repo, proj.registry_path)
    assert git(repo, "rev-list", "--count", "HEAD").strip() == "1"
    assert made.files


# Rollback: a failure after each of steps 4, 5, and 6 --------------------------------------

def _then_fail(real):
    def wrapper(*args, **kwargs):
        real(*args, **kwargs)  # the step really happens...
        raise OSError("injected failure")  # ...and then something breaks

    return wrapper


def exactly(w) -> dict:
    """Everything /new may touch, to the byte: every file but git's own, what's staged, HEAD, and the registry."""
    repo = w.extra["repo"]
    files = {str(p.relative_to(repo)): (p.read_bytes(), p.stat().st_mode) for p in sorted(repo.rglob("*"))
             if p.is_file() and ".git" not in p.relative_to(repo).parts}
    return {"files": files, "folders": sorted(str(p.relative_to(repo)) for p in repo.iterdir()), "head": head(repo),
            "index": git(repo, "ls-files", "-s", "-v"), "status": status(repo), "registry": w.registry_path.read_bytes(),
            "refs": git(repo, "for-each-ref")}


def _half_staged(repo) -> None:
    """A tracked .gitignore with Windows line ends, a file staged in one version and edited since, and one staged as deleted."""
    (repo / ".gitignore").write_bytes(b"*.log\r\n")
    write_raw(repo, "gone.txt", "x\n")
    git(repo, "add", ".gitignore", "gone.txt")
    git(repo, "commit", "-q", "-m", "ignore", "--", ".gitignore", "gone.txt")
    git(repo, "rm", "-q", "gone.txt")
    write_raw(repo, "staged.txt", "edited since it was staged\n")


STEPS = ["copy_template", "write_obsidian_types", "commit_paths", "commit_vault", "register_project"]


@pytest.mark.parametrize("when", ["during", "after"])
@pytest.mark.parametrize("step", STEPS)
def test_a_failure_at_any_step_leaves_exactly_what_was_there(proj, monkeypatch, step, when) -> None:
    """Break target, one case per step. ★ What was staged is staged as it was, to the byte."""
    _half_staged(proj.extra["repo"])
    before = exactly(proj)
    target = registry_mod if step == "register_project" else lifecycle
    real = getattr(target, step)

    def failing(*a, **k):
        if when == "after":
            real(*a, **k)
        elif step in ("commit_paths", "commit_vault"):
            git(proj.extra["repo"], "add", "--", "vault", ".gitignore")  # staged, and then git gave up
        raise OSError("injected failure")

    monkeypatch.setattr(target, step, failing)
    with pytest.raises(LifecycleError, match="injected failure.*Everything was rolled back"):
        new_project("delta", proj.extra["repo"], proj.registry_path)
    now = exactly(proj)
    for what in before:
        assert now[what] == before[what], f"it left {what} changed"


def _ignored(repo) -> None:
    write_raw(repo, ".gitignore", "*.log\n/vault/\n")
    git(repo, "add", ".gitignore")
    git(repo, "commit", "-q", "-m", "ignore the vault", "--", ".gitignore")


def _notes_ignored(repo) -> None:
    write_raw(repo, ".git/info/exclude", "AGENTS.md\n")


def _merging(repo) -> None:
    write_raw(repo, ".git/MERGE_HEAD", head(repo) + "\n")


def _nobody(repo) -> None:
    git(repo, "config", "user.useConfigOnly", "true")
    git(repo, "config", "--unset", "user.email")


@pytest.mark.parametrize("make, said", [(_ignored, r"`/vault/` in \.gitignore, line 2"), (_notes_ignored, "git ignores vault/AGENTS.md"),
                                        (_merging, "a merge is half done"), (lambda r: write_raw(r, ".git/index.lock", ""), "another git program"),
                                        (_nobody, "doesn't know who's committing")],
                         ids=["vault ignored", "a note ignored", "a merge", "git at work", "no name"])
def test_what_git_would_refuse_is_refused_before_anything_changes(proj, monkeypatch, make, said) -> None:
    """★ /new used to leave .gitignore changed and staged when git ignores vault/."""
    for name in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL", "EMAIL"):
        if make is _nobody:
            monkeypatch.delenv(name, raising=False)
    make(proj.extra["repo"])
    lock = proj.extra["repo"] / ".git/index.lock"
    held = lock.exists() and (lock.unlink(), True)[1]  # git itself won't look while it's there
    before = exactly(proj)
    if held:
        lock.touch()
    monkeypatch.setattr(lifecycle, "copy_template", lambda *a: pytest.fail("it changed something first"))
    with pytest.raises(LifecycleError, match=said) as e:
        new_project("delta", proj.extra["repo"], proj.registry_path)
    lock.unlink(missing_ok=True)
    assert "Nothing was changed" in str(e.value) and exactly(proj) == before


def test_rollback_of_a_first_commit(proj, tmp_path, monkeypatch) -> None:
    repo = tmp_path / "fresh"
    repo.mkdir()
    git_init(repo)
    write_raw(repo, "staged.txt", "x\n")
    git(repo, "add", "staged.txt")
    monkeypatch.setattr(registry_mod, "register_project", _then_fail(registry_mod.register_project))
    with pytest.raises(LifecycleError):
        new_project("fresh", repo, proj.registry_path)
    assert subprocess_ok(repo) is False  # an unborn branch again: no HEAD
    assert status(repo).splitlines() == ["A  staged.txt"]
    assert not (repo / "vault").exists()


def subprocess_ok(repo) -> bool:
    import subprocess

    return subprocess.run(["git", "-C", str(repo), "rev-parse", "--verify", "-q", "HEAD"],
                          capture_output=True).returncode == 0


def test_rollback_keeps_a_commit_that_is_no_longer_head(proj, monkeypatch) -> None:
    repo = proj.extra["repo"]

    def commit_then_someone_commits(r, extra=()):
        sha = lifecycle.commit_paths(r, ["vault", *extra], [INIT_MESSAGE], add=["vault", *extra])
        write_raw(repo, "other.txt", "x\n")
        git(repo, "add", "other.txt")
        git(repo, "commit", "-q", "-m", "someone else", "--", "other.txt")
        return sha

    monkeypatch.setattr(lifecycle, "commit_vault", commit_then_someone_commits)
    monkeypatch.setattr(registry_mod, "register_project", _then_fail(registry_mod.register_project))
    with pytest.raises(LifecycleError) as exc:
        new_project("delta", repo, proj.registry_path)
    assert "no longer the init commit" in str(exc.value)
    assert git(repo, "log", "-1", "--format=%s").strip() == "someone else"


# The repo ignores test caches (commit 12c) -------------------------------------------------

def test_new_adds_the_cache_ignores_in_the_init_commit(proj) -> None:
    repo = proj.extra["repo"]
    made = new_project("delta", repo, proj.registry_path)
    assert ".gitignore" in made.files
    text = (repo / ".gitignore").read_text()
    assert "__pycache__/\n" in text and ".pytest_cache/\n" in text
    assert git(repo, "show", "HEAD:.gitignore") == text and ".gitignore" not in status(repo)


def test_an_existing_gitignore_gains_only_the_missing_lines(proj) -> None:
    repo = proj.extra["repo"]
    write_raw(repo, ".gitignore", "*.log\n__pycache__\n")
    git(repo, "add", ".gitignore")
    git(repo, "commit", "-q", "-m", "ignore logs")
    new_project("delta", repo, proj.registry_path)
    assert (repo / ".gitignore").read_text() == "*.log\n__pycache__\n# test caches (added by daedalus /new)\n.pytest_cache/\n"


def test_windows_line_ends_stay(proj) -> None:
    repo = proj.extra["repo"]
    (repo / ".gitignore").write_bytes(b"*.log\r\n.pytest_cache/")
    git(repo, "add", ".gitignore")
    git(repo, "commit", "-q", "-m", "ignore logs")
    new_project("delta", repo, proj.registry_path)
    assert (repo / ".gitignore").read_bytes() == b"*.log\r\n.pytest_cache/\r\n# test caches (added by daedalus /new)\r\n__pycache__/\r\n"


def test_a_gitignore_with_uncommitted_changes_is_left_alone(proj) -> None:
    repo = proj.extra["repo"]
    write_raw(repo, ".gitignore", "*.tmp\n")
    made = new_project("delta", repo, proj.registry_path)
    assert ".gitignore" not in made.files and (repo / ".gitignore").read_text() == "*.tmp\n"


def test_a_failed_new_restores_the_gitignore(proj, monkeypatch) -> None:
    import daedalus.core.lifecycle as lifecycle

    repo = proj.extra["repo"]
    monkeypatch.setattr(lifecycle.registry_mod, "register_project",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("injected")))
    with pytest.raises(LifecycleError, match="injected"):
        new_project("delta", repo, proj.registry_path)
    assert not (repo / ".gitignore").exists() and ".gitignore" not in git(repo, "ls-files")
