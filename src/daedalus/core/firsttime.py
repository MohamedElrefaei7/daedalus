"""The first start on a computer: the list of projects (``vaults.toml``) and the shared vault, when there are none yet.

★ It never changes one that's there. A shared vault he already has is used as it is, and a folder with something else in it is refused.
"""

from __future__ import annotations

import os
import secrets
import shutil
from pathlib import Path

from daedalus import places

from . import registry
from .beginning import CantBegin, who_commits
from .lifecycle import TEMPLATES, write_obsidian_types
from .registry import RegistryError, load_registry
from .vaultio import commit_paths, git, write_lock

MESSAGE = "daedalus: start the shared vault"


def _list(registry_path=None) -> Path:
    return Path(os.path.expanduser(os.fspath(registry_path if registry_path is not None else registry.DEFAULT_REGISTRY)))


def no_project(registry_path=None) -> bool:
    """Whether he has no project yet. A list that's there and can't be read isn't that."""
    if not os.path.lexists(_list(registry_path)):
        return True
    try:
        return not load_registry(registry_path).projects
    except RegistryError:
        return False


def prepare(registry_path=None, shared: Path | None = None) -> bool:
    """Make what's missing. False if there was nothing to do."""
    file, shared = _list(registry_path), places.at("daedalus/shared") if shared is None else shared
    with write_lock():
        if os.path.lexists(file):
            return False
        if not (shared / "AGENTS.md").is_file():
            _make(shared)
        file.parent.mkdir(parents=True, exist_ok=True)
        where = registry._display_path(shared).replace("\\", "\\\\").replace('"', '\\"')
        tmp = file.parent / f".{file.name}.{secrets.token_hex(6)}.tmp"
        try:
            tmp.write_text(f'shared = "{where}"\n\n[projects]\n', encoding="utf-8")
            load_registry(tmp)
            os.replace(tmp, file)
        finally:
            tmp.unlink(missing_ok=True)
    return True


def _make(shared: Path) -> None:
    """In a folder of its own beside it, committed, then moved there in one step."""
    if os.path.lexists(shared) and (not shared.is_dir() or any(shared.iterdir())):
        raise CantBegin("something_there", place=str(shared), what="")
    shared.parent.mkdir(parents=True, exist_ok=True)
    who_commits(shared.parent)
    making = shared.parent / f".{shared.name}.daedalus-{secrets.token_hex(6)}"
    try:
        shutil.copytree(TEMPLATES / "shared-vault", making, ignore=shutil.ignore_patterns(".DS_Store"))
        write_obsidian_types(making)
        git(making, "init", "-q", "-b", "main")
        files = sorted(p.name for p in making.iterdir() if p.name != ".git")
        commit_paths(making, files, [MESSAGE], add=files)
        os.rename(making, shared)
    finally:
        shutil.rmtree(making, ignore_errors=True)


__all__ = ["no_project", "prepare"]
