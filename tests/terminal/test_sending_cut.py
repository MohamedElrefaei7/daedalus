"""Commit 26.0: Daedalus is closed, the login is refused or the net goes while the project is sent, and afterwards it's said truly whether it arrived."""

from __future__ import annotations

import multiprocessing
import os
import threading
import time

import pytest
from core_conftest import head
from test_loop import plain
from test_sending import at, hub  # noqa: F401  (a fixture)
from versions_help import commit, proj, suite, w  # noqa: F401  (fixtures)
from workers_terminal import send_and_be_killed

from daedalus.app import describe, versioning
from daedalus.core import queue, versions
from daedalus.sandbox.exec import stopping
from daedalus.terminal import sending
from daedalus.terminal import versions as acts
from daedalus.terminal.versions import VersionError


@pytest.fixture(autouse=True)
def soon(monkeypatch):
    monkeypatch.setattr(sending, "AGAIN_S", 0.05)


def on_arrival(hub, script: str) -> None:  # noqa: F811
    """What GitHub does before it takes anything."""
    hook = hub / "hooks" / "pre-receive"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text(f"#!/bin/sh\n{script}\n")
    hook.chmod(0o755)


def sent(w, hub) -> bool:  # noqa: F811
    return at(hub, w) == head(w.alpha_repo)


@pytest.mark.parametrize("when", ["before", "during", "after"])
def test_a_daedalus_killed_while_it_sends_knows_afterwards(w, hub, when) -> None:  # noqa: F811
    """Breaks 26.0/5 and 26.0/6 target: a real process, really killed. What's said is what GitHub really has."""
    if when == "during":
        on_arrival(hub, "sleep 1.5")
    ctx = multiprocessing.get_context("spawn")
    child = ctx.Process(target=send_and_be_killed, args=(str(queue.STATE_ROOT), str(w.registry_path), when))
    child.start()
    child.join(60)
    assert child.exitcode == -9
    s = plain(w)
    (a,) = versions.actions("alpha")
    assert a.status == "moving", "it's written down as something it isn't known to be"
    acts.recover(s)
    assert versions.action(a.id).status == "moving", "nobody asked GitHub, and it's settled"
    (got,) = sending.reconcile(s)
    assert (got.status == "done") == sent(w, hub), f"it says {got.status}, and GitHub {'has' if sent(w, hub) else 'has not'} got it"
    assert describe.sent_later(got) == (describe.SENT_AFTER_ALL if sent(w, hub) else describe.SENT_NOT)
    if when != "during":
        assert sent(w, hub) == (when == "after")
    assert sending.unsure(s) == [] and sending.reconcile(s) == []


class Net:
    """The net goes at one git command, and is back when ``down`` is empty."""

    def __init__(self, monkeypatch, *down: str, arrives: bool = False, says: tuple[str, str] = ("", sending.CUT)) -> None:
        self.down, real = set(down), sending._net

        def net(repo, *args, **kw):
            what = next((x for x in ("push", "ls-remote", "fetch") if x in args), "")
            if what in self.down:
                if what == "push" and arrives:
                    real(repo, *args, **kw)
                raise VersionError(describe.SEND_NO_ANSWER, says[0] or "Connection reset by peer", why=says[1])
            return real(repo, *args, **kw)
        monkeypatch.setattr(sending, "_net", net)


def ask_and_send(s, suite) -> versioning.Outcome:  # noqa: F811
    return versioning.settle(s, versioning.do(s, "send", runner=suite).asked.id, True, runner=suite)


@pytest.mark.parametrize("arrives", [True, False])
def test_a_cut_is_looked_into_before_anything_is_said(w, hub, suite, monkeypatch, arrives) -> None:  # noqa: F811
    """★ Break 26.0/5 target, the other half: it had arrived, and git only never heard so."""
    Net(monkeypatch, "push", arrives=arrives)
    got = ask_and_send(plain(w), suite)
    assert sent(w, hub) == arrives
    assert got.what == ("did" if arrives else "no"), f"it says: {got.text}"
    assert got.text == ("Your project is on GitHub. It matches what you have here." if arrives else describe.SEND_NO_ANSWER)


@pytest.mark.parametrize("arrives", [True, False])
def test_while_github_doesnt_answer_he_hears_that_nobody_knows(w, hub, suite, monkeypatch, arrives) -> None:  # noqa: F811
    """★ Break 26.0/5 target: it's never said to be sent, and never said not to be."""
    s = plain(w)
    net = Net(monkeypatch, "push", "ls-remote", arrives=arrives)
    got = ask_and_send(s, suite)
    assert (got.what, got.text) == ("no", describe.SEND_UNSURE)
    (a,) = sending.unsure(s)
    said = describe.record_of_github(True, None, 0, a)
    assert "Nobody knows yet whether it arrived" in said and "last sent" not in said
    (still,) = sending.reconcile(s)
    assert (still.status, describe.sent_later(still)) == ("moving", describe.SENT_UNKNOWN)
    net.down.clear()
    (now,) = sending.reconcile(s)
    assert (now.status == "done") == arrives == sent(w, hub)


def test_a_refused_login_is_said_and_nothing_is_unsure(w, hub, suite, monkeypatch) -> None:  # noqa: F811
    s = plain(w)
    net = Net(monkeypatch, "push", "ls-remote", says=("remote: Invalid username or token.\nfatal: Authentication failed for 'https://github.com/x/y.git/'", sending.LOGIN))
    monkeypatch.setattr(describe, "SEND_NO_ANSWER", describe.SEND_NO_LOGIN)  # what the real one says for this
    got = ask_and_send(s, suite)
    assert (got.what, got.text) == ("no", describe.SEND_NO_LOGIN) and sending.unsure(s) == [] and not sent(w, hub)
    net.down.clear()
    assert ask_and_send(s, suite).what == "did"


@pytest.mark.parametrize(("err", "why"), [("fatal: Authentication failed for 'https://github.com/x/y.git/'", sending.LOGIN),
                                          ("fatal: could not read Username for 'https://github.com': terminal prompts disabled", sending.LOGIN),
                                          ("git@github.com: Permission denied (publickey).", sending.LOGIN),
                                          (" ! [rejected]        a -> master (fetch first)", sending.REFUSED),
                                          (" ! [remote rejected] a -> master (pre-receive hook declined)", sending.REFUSED),
                                          ("fatal: unable to access 'https://github.com/': Could not resolve host: github.com", sending.CUT),
                                          ("error: RPC failed; curl 56 Recv failure: Connection reset by peer", sending.CUT)])
def test_what_git_says_is_told_apart(w, tmp_path, monkeypatch, err, why) -> None:  # noqa: F811
    fake = tmp_path / "bin" / "git"
    fake.parent.mkdir()
    fake.write_text(f"#!/bin/sh\necho \"{err}\" >&2\nexit 128\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake.parent}{os.pathsep}{os.environ['PATH']}")
    with pytest.raises(VersionError) as e:
        sending._net(w.alpha_repo, "push", "origin")
    assert e.value.why == why and (str(e.value) == describe.SEND_NO_LOGIN) == (why == sending.LOGIN)


def test_one_that_a_hook_there_refuses_wasnt_sent(w, hub, suite) -> None:  # noqa: F811
    on_arrival(hub, "exit 1")
    got = ask_and_send(plain(w), suite)
    assert (got.what, got.text) == ("no", describe.SEND_NO_ANSWER) and not sent(w, hub) and versions.actions("alpha")[-1].status == "failed"


def test_closing_daedalus_ends_the_send_and_leaves_it_open(w, hub, suite) -> None:  # noqa: F811
    """★ Nothing goes on sending behind his back: git ends with Daedalus, within a moment."""
    on_arrival(hub, "sleep 20")
    s, stop = plain(w), threading.Event()
    threading.Timer(1.5, stop.set).start()
    began = time.monotonic()
    with stopping(stop):
        got = ask_and_send(s, suite)
    assert time.monotonic() - began < 10 and got.text == describe.SEND_UNSURE and len(sending.unsure(s)) == 1


def test_it_isnt_called_failed_when_somebody_added_to_it_since(w, hub, suite, monkeypatch, tmp_path) -> None:  # noqa: F811
    from test_sending import theirs

    s = plain(w)
    net = Net(monkeypatch, "push", "ls-remote", arrives=True)
    ask_and_send(s, suite)
    theirs(w, hub, tmp_path, {"src/theirs.py": "T = 1\n"})
    net.down.clear()
    assert [a.status for a in sending.reconcile(s)] == ["done"]


def test_the_next_send_settles_it_first(w, hub, suite, monkeypatch) -> None:  # noqa: F811
    s = plain(w)
    net = Net(monkeypatch, "push", "ls-remote", arrives=True)
    ask_and_send(s, suite)
    net.down.clear()
    commit(w, {"src/new.py": "N = 1\n"})
    assert ask_and_send(s, suite).what == "did" and sent(w, hub)
    assert [a.status for a in versions.actions("alpha") if a.kind == "send"] == ["done", "done"]


def test_what_arrives_a_moment_after_the_cut_isnt_called_lost(w, hub, suite, monkeypatch) -> None:  # noqa: F811
    """★ Break 26.0/5 target: GitHub had everything when the line went, and takes it while Daedalus is already asking."""
    s, real, asked = plain(w), sending._net, []

    def net(repo, *args, **kw):
        if "push" in args:
            raise VersionError(describe.SEND_NO_ANSWER, "Connection reset by peer", why=sending.CUT)
        if "ls-remote" in args:
            asked.append(1)
            if len(asked) == 2:
                real(repo, "push", "-q", "origin", "HEAD")
        return real(repo, *args, **kw)
    monkeypatch.setattr(sending, "_net", net)
    got = ask_and_send(s, suite)
    assert sent(w, hub) and got.what == "did", got.text
