"""Commit 16: old venvs are pruned. A venv unused for a day, or half built, goes; the current one, a recently used
one, and every other project's stay."""

from __future__ import annotations

import os
import time

from sandbox_fakes import FakeExecutor, make_venv, project

from daedalus.sandbox import venv

OLD = time.time() - venv.PRUNE_AFTER_S - 60


def aged(path, when: float = OLD):
    os.utime(path / venv.READY, (when, when))
    return path


def test_old_and_half_built_venvs_of_the_project_are_pruned(world, tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(venv, "VENV_ROOT", tmp_path / "venvs")
    repo = project(world.alpha_repo)
    root = venv.venv_root()
    stale = aged(make_venv(root / "alpha-aaaaaaaaaaaa"))
    recent = make_venv(root / "alpha-bbbbbbbbbbbb")  # used within the day: a run may still be on it
    half = make_venv(root / "alpha-cccccccccccc", ready=False)
    other = aged(make_venv(root / "alpha2-aaaaaaaaaaaa"))  # another project whose name starts with alpha
    unrelated = root / "notes"
    unrelated.mkdir()

    current = venv.ensure_venv("alpha", repo, FakeExecutor())

    assert (current / venv.READY).is_file()
    assert not stale.exists() and not half.exists()
    assert recent.exists() and other.exists() and unrelated.exists()


def test_using_a_venv_marks_it_used_so_it_is_kept(world, tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(venv, "VENV_ROOT", tmp_path / "venvs")
    repo = project(world.alpha_repo)
    current = aged(make_venv(venv.venv_path("alpha", repo)))
    fake = FakeExecutor()
    assert venv.ensure_venv("alpha", repo, fake) == current
    assert fake.syncs == [], "a built venv isn't rebuilt"
    assert time.time() - (current / venv.READY).stat().st_mtime < 60, "use touched it"
    # The lock changes: the new venv is built, and the old one, used just now, survives the day.
    (repo / "uv.lock").write_text("version = 1\n# changed\n")
    venv.ensure_venv("alpha", repo, FakeExecutor())
    assert current.exists()
    aged(current)
    venv.ensure_venv("alpha", repo, FakeExecutor())
    assert not current.exists()


def test_a_symlink_named_like_a_venv_is_left_alone(world, tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(venv, "VENV_ROOT", tmp_path / "venvs")
    repo = project(world.alpha_repo)
    target = aged(make_venv(tmp_path / "elsewhere"))
    root = venv.venv_root()
    root.mkdir(parents=True)
    (root / "alpha-dddddddddddd").symlink_to(target)
    venv.ensure_venv("alpha", repo, FakeExecutor())
    assert (target / "bin").is_dir() and (root / "alpha-dddddddddddd").is_symlink()
