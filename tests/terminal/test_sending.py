"""Sending the project to GitHub (commit 25.0): a real push to a folder that stands in for it. Nothing here goes to the internet."""

from __future__ import annotations

import subprocess

import pytest
from core_conftest import git, head
from test_loop import plain
from versions_help import code, commit, finished, proj, spy_git, suite, w, write  # noqa: F401  (three are fixtures)

from daedalus.app import describe, versioning
from daedalus.core import versions
from daedalus.terminal import sending
from daedalus.terminal.versions import VersionError

FAKE = "sk-" + "a1B2c3D4e5F6g7H8" * 2  # made up here, and never a real one


@pytest.fixture
def hub(w, tmp_path, monkeypatch):
    """An empty repository standing in for GitHub's."""
    monkeypatch.setattr(sending, "visibility", lambda url: sending.UNKNOWN)
    there = tmp_path / "hub.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "master", str(there)], check=True)
    git(w.alpha_repo, "remote", "add", "origin", str(there))
    return there


def branch(w) -> str:
    return git(w.alpha_repo, "symbolic-ref", "--short", "HEAD").strip()


def at(hub, w) -> str:
    return subprocess.run(["git", "-C", str(hub), "rev-parse", "-q", "--verify", f"refs/heads/{branch(w)}"], capture_output=True, text=True).stdout.strip()


def theirs(w, hub, tmp_path, files, message="from another computer") -> str:
    """Work that's on GitHub and not here."""
    other = tmp_path / "other"
    subprocess.run(["git", "clone", "-q", "-b", branch(w), str(hub), str(other)], check=True)
    git(other, "config", "user.name", "x")
    git(other, "config", "user.email", "x@example.com")
    write(other, files)
    git(other, "add", "-A")
    git(other, "commit", "-q", "-m", message)
    git(other, "push", "-q", "origin", branch(w))
    return git(other, "rev-parse", "HEAD").strip()


def test_he_is_asked_once_and_then_it_matches(w, hub, suite) -> None:
    s = plain(w)
    got = versioning.do(s, "send", runner=suite)
    assert got.what == "ask" and at(hub, w) == "", "it was sent without his yes"
    assert "I couldn't find out who can see it there." in got.text and "Your notes go with it." in got.text
    done = versioning.settle(s, got.asked.id, True, runner=suite)
    assert (done.what, done.text) == ("did", "Your project is on GitHub. It matches what you have here.") and at(hub, w) == head(w.alpha_repo)
    assert versioning.settle(s, got.asked.id, True, runner=suite).text == describe.VERSION_ANSWERED
    assert versioning.do(s, "send", runner=suite).text == describe.SEND_NOTHING


@pytest.mark.parametrize(("name", "text", "what"), [
    ("src/client.py", f'KEY = "{FAKE}"\n', "an API key"),
    ("notes.txt", "-----BEGIN OPENSSH PRIVATE KEY-----\nabc\n", "a private key"),
    ("src/db.py", 'password = "h4ndsOffThis1now"\n', "a password"),
    (".env", "A=1\n", "a file for keys or passwords"),
])
def test_nothing_is_sent_while_a_key_would_go_with_it(w, hub, suite, name, text, what) -> None:
    """★ Break 6 target: in a file as it is now, and in one that was taken out again."""
    s = plain(w)
    commit(w, {"src/ok.py": 'password = input("Password: ")\ntoken = os.environ["TOKEN"]\n', ".env.example": "KEY=\n"})
    assert sending.keys_in(w.alpha_repo, head(w.alpha_repo), "") == [], "ordinary code can't be sent"
    write(w.alpha_repo, {name: text})
    git(w.alpha_repo, "add", "-f", name)
    git(w.alpha_repo, "commit", "-q", "-m", "oops")
    for _ in range(2):
        got = versioning.do(s, "send", runner=suite)
        assert got.what == "ask" and name in got.text and what in got.text, f"it would have been sent: {got.text}"
        assert FAKE not in got.text + got.detail and "h4nds" not in got.text + got.detail
        with pytest.raises(VersionError):
            sending.send(s, runner=suite)
        assert at(hub, w) == "", "it was sent"
        if (w.alpha_repo / name).exists():
            git(w.alpha_repo, "rm", "-q", name)
            git(w.alpha_repo, "commit", "-q", "-m", "taken out again")


def test_what_github_has_comes_in_first_and_is_never_overwritten(w, hub, suite, tmp_path, monkeypatch) -> None:
    """★ Break 7 target."""
    s = plain(w)
    sending.send(s, runner=suite)
    there = theirs(w, hub, tmp_path, {"src/theirs.py": "T = 1\n"})
    commit(w, {"src/mine.py": "M = 1\n"})
    got = versioning.do(s, "send", runner=suite)
    assert "GitHub has work that isn't here yet." in got.text
    calls = spy_git(monkeypatch)
    versioning.settle(s, got.asked.id, True, runner=suite)
    assert {"src/theirs.py", "src/mine.py"} <= set(code(w)) and at(hub, w) == head(w.alpha_repo)
    assert git(hub, "merge-base", there, head(w.alpha_repo)).strip() == there, "GitHub's work was overwritten"
    assert suite.ran, "it came in unchecked"
    pushes = [a for _, a in calls if "push" in a]
    assert pushes and not any(x.startswith(("-f", "--force", "+")) or ":+" in x for a in pushes for x in a)


def test_github_work_that_clashes_or_fails_stops_it(w, hub, suite, tmp_path) -> None:
    s = plain(w)
    commit(w, {"src/a.py": "A = 1\n"})
    sending.send(s, runner=suite)
    there = theirs(w, hub, tmp_path, {"src/a.py": "A = 2\n", "tests/test_new.py": "# needs src/no.py: x\n"})
    before = head(w.alpha_repo)
    with pytest.raises(VersionError, match="doesn't work together"):
        sending.send(s, runner=suite)
    commit(w, {"src/a.py": "A = 3\n"})
    with pytest.raises(VersionError) as e:
        sending.send(s, runner=suite)
    assert str(e.value) == describe.VERSION_CLASH and at(hub, w) == there and git(w.alpha_repo, "rev-parse", "HEAD^").strip() == before


def test_github_moving_at_the_last_moment_is_refused_not_overwritten(w, hub, suite, tmp_path, monkeypatch) -> None:
    s = plain(w)
    sending.send(s, runner=suite)
    commit(w, {"src/mine.py": "M = 1\n"})
    real, moved = versions.begin, []

    def begin(*a, **k):
        moved.append(theirs(w, hub, tmp_path, {"src/theirs.py": "T = 1\n"}))
        return real(*a, **k)
    monkeypatch.setattr(versions, "begin", begin)
    with pytest.raises(VersionError, match="didn't take it"):
        sending.send(s, runner=suite)
    assert at(hub, w) == moved[0] and versions.actions("alpha")[-1].status == "failed"


def test_a_yes_from_before_anything_changed_sends_nothing(w, hub, suite) -> None:
    s = plain(w)
    got = versioning.do(s, "send", runner=suite)
    (w.alpha / "inbox").mkdir(exist_ok=True)
    commit(w, {"vault/inbox/private.md": "not meant to go\n"})
    assert versioning.settle(s, got.asked.id, True, runner=suite).text == describe.VERSION_MOVED_ON and at(hub, w) == ""
    assert versions.asked(got.asked.id).status == "stale"


def test_a_project_with_no_place_on_github(w, suite) -> None:
    assert versioning.do(plain(w), "send", runner=suite).text == describe.SEND_NOWHERE


@pytest.mark.parametrize(("code_", "err", "said"), [(0, "", "public"), (128, "remote: Repository not found.", "private"),
                                                   (128, "Could not resolve host: github.com", "unknown")])
def test_who_can_see_it_is_only_said_when_its_known(monkeypatch, code_, err, said) -> None:
    ran = []

    def run(argv, **kw):
        ran.append((argv, kw["env"]))
        return subprocess.CompletedProcess(argv, code_, "", err)
    monkeypatch.setattr(sending.subprocess, "run", run)
    assert sending.visibility("git@github.com:someone/thing.git") == said
    argv, env = ran[0]
    assert argv[-2:] == ["https://github.com/someone/thing", "HEAD"] and "credential.helper=" in argv and env["HOME"] == "/var/empty", "his login was used"
    assert sending.visibility("ssh://elsewhere/x.git") == "unknown" and len(ran) == 1


def test_work_that_isnt_in_the_project_isnt_sent(w, hub, suite) -> None:
    s, run = plain(w), finished(w, "fares", {"src/fares.py": "1\n"})
    sending.send(s, runner=suite)
    assert git(hub, "for-each-ref", "--format=%(refname)").split() == [f"refs/heads/{branch(w)}"] and run.branch not in git(hub, "for-each-ref")
