"""Branches and HEAD are read from git's own files, and always say what git says."""

from __future__ import annotations

import subprocess

import pytest
from conftest import git, git_commit_all, git_init, head, staged, write_raw

from daedalus.core import gitrefs, lint, vaultio, worktree


def asked(repo, ref: str) -> str | None:
    out = subprocess.run(["git", "-C", str(repo), "rev-parse", "--verify", "-q", ref], capture_output=True, text=True)
    return out.stdout.strip() or None


@pytest.fixture
def repo(tmp_path):
    at = tmp_path / "r"
    at.mkdir()
    git_init(at)
    return at


def same(at, *branches: str) -> None:
    assert gitrefs.head(at) == asked(at, "HEAD")
    for b in branches:
        assert gitrefs.branch(at, b) == asked(at, f"refs/heads/{b}"), b


def test_it_says_what_git_says_through_a_repos_life(repo, tmp_path) -> None:
    """Break 1 target: loose, packed, loose again over packed, a linked worktree, detached, deleted."""
    names = ("main", "agent/a", "agent/a-1", "gone", "agent")
    same(repo, *names)
    assert gitrefs.head(repo) is None, "no commit yet"
    write_raw(repo, "a.txt", "1\n")
    git_commit_all(repo)
    git(repo, "branch", "agent/a")
    same(repo, *names)
    git(repo, "pack-refs", "--all")
    same(repo, *names)
    write_raw(repo, "a.txt", "2\n")
    git_commit_all(repo)
    same(repo, *names)
    assert gitrefs.branch(repo, "main") != gitrefs.branch(repo, "agent/a")
    wt = tmp_path / "wt"
    git(repo, "worktree", "add", "-q", "-b", "agent/a-1", str(wt), "agent/a")
    write_raw(wt, "b.txt", "1\n")
    git_commit_all(wt)
    same(repo, *names)
    same(wt, *names)
    assert gitrefs.head(wt) == gitrefs.branch(repo, "agent/a-1") != gitrefs.head(repo)
    git(wt, "checkout", "-q", "--detach", "HEAD~1")
    same(wt, *names)
    git(repo, "gc", "-q", "--prune=now")
    same(repo, *names)
    git(repo, "branch", "-D", "agent/a")
    same(repo, *names)
    assert gitrefs.branch(repo, "agent/a") is None


def test_what_isnt_plain_is_gits_to_answer(repo, monkeypatch) -> None:
    """Break 2 target: it never guesses."""
    write_raw(repo, "src/a.txt", "1\n")
    git_commit_all(repo)
    for at in (repo / "src", repo / "nowhere"):
        with pytest.raises(gitrefs.NotPlain):
            gitrefs.head(at)
    for name in ("../main", "a..b", "-x", "a/", "/a", "a b", "a.lock", "a.lock/b", "", "HEAD^{tree}"):
        with pytest.raises(gitrefs.NotPlain):
            gitrefs.branch(repo, name)
    (repo / ".git/refs/heads/odd").write_text("ref: refs/heads/main\n")
    with pytest.raises(gitrefs.NotPlain):
        gitrefs.branch(repo, "odd")
    sha = asked(repo, "HEAD")
    assert worktree.head_of(repo, "odd") == sha == vaultio.head_or_none(repo / "src"), "git answers instead"
    with monkeypatch.context() as mp:
        mp.setenv("GIT_DIR", str(repo / ".git"))
        with pytest.raises(gitrefs.NotPlain):
            gitrefs.head(repo)
    (repo / ".git/reftable").mkdir()
    with pytest.raises(gitrefs.NotPlain):
        gitrefs.head(repo)


def test_what_git_couldnt_say_is_never_kept(repo, monkeypatch) -> None:
    """Break 3 target: answers about a commit are kept, since it never changes, but a failure isn't an answer."""
    write_raw(repo, "a.txt", "1\n")
    git_commit_all(repo)
    first = asked(repo, "HEAD")
    write_raw(repo, "b.txt", "1\n")
    git_commit_all(repo)
    last = asked(repo, "HEAD")
    real, started = subprocess.run, []

    def failing(argv, **kw):
        started.append(argv)
        return real(["git", "--no-such-option"], **kw)

    with monkeypatch.context() as mp:
        mp.setattr(subprocess, "run", failing)
        assert not worktree.contains(repo, last, first) and lint._head_files(repo) == set()
        assert len(started) == 2
    assert worktree.contains(repo, last, first) and not worktree.contains(repo, first, last)
    assert lint._head_files(repo) == {"a.txt", "b.txt"}
    monkeypatch.setattr(subprocess, "run", failing)
    started.clear()
    assert worktree.contains(repo, last, first) and lint._head_files(repo) == {"a.txt", "b.txt"} and not started


def test_every_test_gets_its_own_clone_of_a_shared_world(tmp_path) -> None:
    """Break 4 target: what one test writes or commits never reaches the next."""
    def change(w) -> None:
        write_raw(w.alpha_repo, "src/a.py", "A = 1\n")
        git_commit_all(w.alpha_repo)

    one = staged(tmp_path / "one", "test-gitrefs", change)
    write_raw(one.alpha_repo, "src/a.py", "A = 2\n")
    git_commit_all(one.alpha_repo)
    two = staged(tmp_path / "two", "test-gitrefs", change)
    assert (two.alpha_repo / "src/a.py").read_text() == "A = 1\n" and git(two.alpha_repo, "status", "--porcelain") == ""
    assert head(one.alpha_repo) != head(two.alpha_repo) and str(tmp_path) in str(two.registry.projects["alpha"])
