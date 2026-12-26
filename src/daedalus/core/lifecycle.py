"""Project lifecycle: ``/new <name> --repo <path>`` creates a project vault and registers it.

★ Everything that can be checked is checked before the first file changes (commit 22e), so a refusal has nothing to undo.
Steps, in order; any failure rolls back every step before it, in reverse:

  1. the name is valid under the registry's rules and not registered yet;
  2. --repo is an existing git repo (its top level), with no .obsidian/ at its root;
  3. <repo>/vault/ doesn't exist, or is empty; and git would take the commit: it doesn't ignore vault/, no merge or
     rebase is half done, no other git program is at work, and it knows who's committing;
  4. templates/project-vault/ is copied into <repo>/vault/, and
     vault/.obsidian/types.json is written, pinning Obsidian's property types
     (created a Date; the list keys Lists), so the Properties panel writes real
     YAML lists. The templates hold no .obsidian/ (commit 1), so it's written here;
  5. exactly the new vault/ paths are committed in the project repo, as
     "init: daedalus vault from template", with a path-limited commit:
     anything already staged or modified there stays exactly as it was;
  6. the project is registered in vaults.toml;
  7. the one manual step (Obsidian can't register a vault by path) is returned
     for the REPL to print.

★ Rollback puts back exactly what was there: the registry's bytes; HEAD, only if the init commit is still HEAD and touches
only vault/ and .gitignore; git's index, byte for byte, so what was staged is staged as it was; .gitignore's bytes and
mode; and no vault/.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import registry as registry_mod
from .registry import PROJECT_NAME, SHARED_NAME, RegistryError, load_registry, obsidian_mistake
from .vaultio import CommitFailed, commit_path, commit_paths, git, head_or_none, write_lock

# What git keeps while something is half done, and what that is.
UNFINISHED = {"MERGE_HEAD": "a merge", "CHERRY_PICK_HEAD": "a cherry-pick", "REVERT_HEAD": "a revert",
              "rebase-merge": "a rebase", "rebase-apply": "a rebase"}

TEMPLATES = Path(__file__).resolve().parents[3] / "templates"  # the daedalus repo (editable install)
# Obsidian's property types for a new vault: "multitext" is Obsidian's List type. The list keys that hold strings
# (schema.STRING_LIST_KEYS); decisions and tasks hold mappings, which Obsidian's list editor can't edit.
OBSIDIAN_TYPES = {"created": "date", **{key: "multitext" for key in (
    "related", "shared_refs", "project_refs", "protected", "code", "options", "applies_to", "owns", "can_run")}}
OBSIDIAN_TYPES_FILE = ".obsidian/types.json"
INIT_MESSAGE = "init: daedalus vault from template"
VAULT_DIR = "vault"
GITIGNORE = ".gitignore"
# Caches a project's test runs leave in its repo (commit 12c): /new makes sure the repo ignores them.
CACHE_IGNORES = ("__pycache__/", ".pytest_cache/")
_SKIP = shutil.ignore_patterns(".DS_Store")


class LifecycleError(Exception):
    """/new was refused or failed; everything it did has been rolled back."""


@dataclass(frozen=True)
class NewProject:
    name: str
    repo: Path
    vault: Path
    commit_sha: str
    files: tuple[str, ...]  # repo-relative paths in the init commit

    def instructions(self) -> str:
        return (
            f"Registered {self.name!r} at {self.vault} (commit {self.commit_sha[:7]}).\n"
            "\n"
            "One manual step: Obsidian can't register a vault by path. In Obsidian, choose "
            "Open another vault → Open folder as vault, and pick exactly this folder:\n"
            f"    {self.vault}\n"
            f"(the vault/ folder, not {self.repo}). Then, in that vault:\n"
            "  • Settings → Core plugins → turn on Templates; set its template folder location to `templates`.\n"
            "  • Settings → Files and links → Deleted files → Move to system trash.\n"
            f"(Property types are already set in {OBSIDIAN_TYPES_FILE}: `created` is a Date, and the list keys "
            "are Lists.)\n"
            f"Then /vault {self.name} to switch to it."
        )


def template_files(templates: Path = TEMPLATES) -> list[str]:
    """The project template's files, relative to the template root, sorted."""
    root = templates / "project-vault"
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        for name in filenames:
            if name != ".DS_Store":
                out.append(Path(dirpath, name).relative_to(root).as_posix())
    return sorted(out)


def _check_name(name: str, registry_path) -> None:
    if name == SHARED_NAME:
        raise LifecycleError(f"project name '{SHARED_NAME}' is reserved for the shared vault")
    if not PROJECT_NAME.fullmatch(name or ""):
        raise LifecycleError(f"project name {name!r} must be letters, digits, '-' or '_', starting with a letter or digit")
    try:
        reg = load_registry(registry_path)
    except RegistryError as e:
        raise LifecycleError(str(e)) from None
    if name in reg.projects:
        raise LifecycleError(f"project {name!r} is already registered ({reg.projects[name]})")


def _check_repo(repo_arg: str | os.PathLike[str]) -> Path:
    repo = Path(os.path.realpath(os.path.expanduser(os.fspath(repo_arg))))
    if not repo.is_dir():
        raise LifecycleError(f"--repo {repo} is not a folder")
    try:
        top = git(repo, "rev-parse", "--show-toplevel").strip()
    except CommitFailed:
        raise LifecycleError(f"--repo {repo} is not a git repo; run `git init` there first") from None
    if Path(os.path.realpath(top)) != repo:
        raise LifecycleError(f"--repo {repo} is inside the git repo {top}; pass the repo's top-level folder")
    if (repo / ".obsidian").exists():
        raise LifecycleError(obsidian_mistake(repo, repo / VAULT_DIR))
    return repo


def _check_vault_dir(vault: Path) -> bool:
    """True if vault/ already exists (empty)."""
    if os.path.lexists(vault):
        if vault.is_symlink() or not vault.is_dir():
            raise LifecycleError(f"{vault} exists and isn't a folder")
        if any(vault.iterdir()):
            raise LifecycleError(f"{vault} exists and isn't empty; /new only creates a vault from the template")
        return True
    return False


def git_path(repo: Path, name: str) -> Path:
    return repo / git(repo, "rev-parse", "--git-path", name).strip()


def _check_git(repo: Path, templates: Path) -> None:
    """★ Whether git would take the init commit, asked before anything is written."""
    files = [f"{VAULT_DIR}/{f}" for f in template_files(templates)]
    try:
        said = git(repo, "check-ignore", "-v", "--no-index", "--", *files).splitlines()
    except CommitFailed as e:  # exit 1 is git's way of saying that none is ignored
        if e.args and "exit 1)" not in str(e):
            raise LifecycleError(f"git couldn't say whether it ignores {VAULT_DIR}/: {e}") from None
        said = []
    if said:
        where, _, path = said[0].partition("\t")
        source, line, pattern = where.split(":", 2) if where.count(":") >= 2 else (where, "", "")
        raise LifecycleError(f"git ignores {path} because of `{pattern}` in {source}, line {line}, so the vault can't be committed. "
                             "Take that line out, then try again. Nothing was changed.")
    for name, what in UNFINISHED.items():
        if git_path(repo, name).exists():
            raise LifecycleError(f"{what} is half done in {repo}. Finish or abort it first. Nothing was changed.")
    if (lock := git_path(repo, "index.lock")).exists():
        raise LifecycleError(f"another git program is at work in {repo} ({lock} exists). Nothing was changed.")
    try:
        git(repo, "var", "GIT_COMMITTER_IDENT")
        git(repo, "var", "GIT_AUTHOR_IDENT")
    except CommitFailed:
        raise LifecycleError(f"git doesn't know who's committing in {repo}. Set user.name and user.email with `git config`, then try "
                             "again. Nothing was changed.") from None


def copy_template(vault: Path, templates: Path = TEMPLATES) -> None:
    shutil.copytree(templates / "project-vault", vault, ignore=_SKIP, dirs_exist_ok=True)
    for note in sorted((vault / "agents").glob("*.md")):  # the first agents are notes, not templates: dated today
        note.write_text(note.read_text("utf-8").replace("{{date}}", dt.date.today().isoformat()), encoding="utf-8")


def obsidian_types_json() -> bytes:
    """types.json as Obsidian serializes it (JSON.stringify(data, null, 2)): 2-space indent, no trailing newline."""
    return json.dumps({"types": OBSIDIAN_TYPES}, indent=2, ensure_ascii=False).encode("utf-8")


def write_obsidian_types(vault: Path) -> Path:
    """vault/.obsidian/types.json, with exactly OBSIDIAN_TYPES, byte for byte as Obsidian would write it."""
    path = vault / OBSIDIAN_TYPES_FILE
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(obsidian_types_json())
    return path


def cache_ignores(repo: Path) -> bytes | None:
    """The repo's .gitignore with the cache lines added, or None if nothing needs adding. One with uncommitted changes, one
    git doesn't track, or a link is yours: left alone. ★ Every other byte stays, line ends included."""
    path = repo / GITIGNORE
    old = b""
    if os.path.lexists(path):
        if path.is_symlink() or not path.is_file() or git(repo, "status", "--porcelain", "--ignored", "--", GITIGNORE).strip():
            return None
        old = path.read_bytes()
    end = b"\r\n" if b"\r\n" in old else b"\n"
    have = {line.strip() for line in old.splitlines()}
    missing = [m for line in CACHE_IGNORES if (m := line.encode()) not in have and m.rstrip(b"/") not in have]
    if not missing:
        return None
    head = old if not old or old.endswith(b"\n") else old + end
    return head + b"".join(line + end for line in (b"# test caches (added by daedalus /new)", *missing))


def commit_vault(repo: Path, extra: tuple[str, ...] = ()) -> str:
    """Commit exactly vault/ (and ``extra``: the .gitignore lines /new added) in ``repo``, path-limited."""
    if not extra:
        return commit_path(repo, VAULT_DIR, [INIT_MESSAGE], add=True)
    return commit_paths(repo, [VAULT_DIR, *extra], [INIT_MESSAGE], add=[VAULT_DIR, *extra])


def _commit_files(repo: Path, sha: str) -> list[str]:
    out = git(repo, "show", "--name-only", "--format=", "-z", sha)
    return sorted(p for p in out.split("\0") if p)


def put_file(path: Path, before: tuple[bytes, int] | None) -> None:
    """``path`` exactly as it was: its bytes and mode, or not there."""
    if before is None:
        path.unlink(missing_ok=True)
    elif not path.is_file() or path.read_bytes() != before[0] or path.stat().st_mode != before[1]:
        tmp = path.with_name(f".{path.name}.daedalus-{os.getpid()}")
        tmp.write_bytes(before[0])
        os.chmod(tmp, before[1] & 0o7777)
        os.replace(tmp, path)


def file_now(path: Path) -> tuple[bytes, int] | None:
    return (path.read_bytes(), path.stat().st_mode) if path.is_file() else None


def _undo_commit(repo: Path, parent: str | None, index: tuple[bytes, int] | None) -> str | None:
    """Undo the init commit if it's still HEAD and touches only what /new wrote, and put git's index back as it was. Returns
    why not, or None. Tolerates a step 5 that never committed (HEAD is still ``parent``)."""
    sha = head_or_none(repo)
    if sha is not None and sha != parent:
        if git(repo, "log", "-1", "--format=%s", sha).strip() != INIT_MESSAGE:
            return f"HEAD ({sha[:7]}) is no longer the init commit, so it was left in place"
        if any(not p.startswith(VAULT_DIR + "/") and p != GITIGNORE for p in _commit_files(repo, sha)):
            return f"the init commit {sha[:7]} touches files outside {VAULT_DIR}/, so it was left in place"
        if parent is None:
            git(repo, "update-ref", "-d", "HEAD", sha)  # it was the repo's first commit: back to an unborn branch
        else:
            git(repo, "update-ref", "HEAD", parent, sha)
    put_file(git_path(repo, "index"), index)
    return None


def _unregister(name: str, registry_path, state_path, before: bytes) -> None:
    if name not in load_registry(registry_path).projects:
        return
    src, _ = registry_mod._registry_file(registry_path)
    registry_mod.unregister_project(name, registry_path, state_path)
    if tomllib.loads(src.read_text("utf-8")) == tomllib.loads(before.decode("utf-8")):  # nobody else changed it meanwhile
        put_file(src, (before, src.stat().st_mode))


def new_project(name: str, repo_arg: str | os.PathLike[str], registry_path=None, state_path=None,
                templates: Path = TEMPLATES) -> NewProject:
    """Create <repo>/vault/ from the template, commit it, register it; roll back on any failure.

    Each step's undo is armed before the step runs and tolerates a step that
    only half happened, so a failure anywhere (even mid-step) rolls back fully.
    """
    _check_name(name, registry_path)  # 1
    repo = _check_repo(repo_arg)  # 2
    vault = repo / VAULT_DIR
    existed = _check_vault_dir(vault)  # 3
    _check_git(repo, templates)
    registry_file, _ = registry_mod._registry_file(registry_path)

    def remove_copy() -> None:
        if existed:
            for child in vault.iterdir():
                shutil.rmtree(child) if child.is_dir() and not child.is_symlink() else child.unlink()
        else:
            shutil.rmtree(vault, ignore_errors=True)

    undo: list[tuple[str, Callable[[], str | None]]] = []
    with write_lock():
        parent, index, registered = head_or_none(repo), file_now(git_path(repo, "index")), registry_file.read_bytes()
        ignore, new_ignore = file_now(repo / GITIGNORE), cache_ignores(repo)
        try:
            undo.append(("remove the copied vault/", remove_copy))
            copy_template(vault, templates)  # 4
            write_obsidian_types(vault)
            if new_ignore is not None:  # the repo ignores test caches (__pycache__/, .pytest_cache/)
                undo.append(("restore .gitignore", lambda: put_file(repo / GITIGNORE, ignore)))
                (repo / GITIGNORE).write_bytes(new_ignore)

            undo.append(("undo the init commit", lambda: _undo_commit(repo, parent, index)))
            sha = commit_vault(repo, () if new_ignore is None else (GITIGNORE,))  # 5

            undo.append(("unregister", lambda: _unregister(name, registry_path, state_path, registered)))
            registry_mod.register_project(name, vault, registry_path)  # 6

            made = NewProject(name, repo, vault, sha, tuple(_commit_files(repo, sha)))
        except BaseException as e:
            problems = []
            for what, step in reversed(undo):
                try:
                    note = step()
                    if note:
                        problems.append(note)
                except Exception as undo_error:  # keep undoing the rest
                    problems.append(f"couldn't {what}: {undo_error}")
            detail = f" Rollback: {'; '.join(problems)}." if problems else " Everything was rolled back."
            if isinstance(e, Exception):
                raise LifecycleError(f"/new {name} failed: {e}.{detail}") from e
            raise
    return made  # 7: the REPL prints made.instructions()
