"""The executor: the one place a process is spawned. Tests inject a fake, so they can see every spawn.

spawn() runs argv in exec form (no shell) in its own session, so a timeout
can kill the whole process group: SIGTERM, up to 2 s for it to exit, then
SIGKILL. Whatever the outcome, the group is SIGKILLed once the leader is done,
so a background child can't outlive its run, and the group is confirmed gone.
★ Stop (``stopping``) ends a run the same way, at once: SIGTERM, up to 2 s, SIGKILL, then ``Stopped``. A child that
left the group is the runner's to find (``marks``).
Output goes to unnamed temp files, of which the last 2 MB each is kept.
"""

from __future__ import annotations

import contextlib
import contextvars
import os
import resource
import signal
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Mapping, Protocol, Sequence

from .errors import RunnerError

TAIL_BYTES = 2 * 1024 * 1024  # commit 22e: enough to list 20,000 passing tests; 200 KB lost the list at about 2,500
TERM_GRACE_S = 2.0
GONE_WAIT_S = 3.0
STOP_POLL_S = 0.05

_stop: contextvars.ContextVar[threading.Event | None] = contextvars.ContextVar("daedalus_stop", default=None)


class Stopped(KeyboardInterrupt):
    """Mohamed pressed Stop while a command ran. Like Ctrl-C, so nothing takes it for the command's own failure."""

    def __init__(self) -> None:
        super().__init__("stopped")


def stop_asked() -> bool:
    """Whether Stop was pressed for the work this thread is doing."""
    event = _stop.get()
    return event is not None and event.is_set()


@contextlib.contextmanager
def stopping(event: threading.Event) -> Iterator[None]:
    """Commands started inside end as soon as ``event`` is set, and none starts after it."""
    token = _stop.set(event)
    try:
        yield
    finally:
        _stop.reset(token)


def check_stopped() -> None:
    event = _stop.get()
    if event is not None and event.is_set():
        raise Stopped()


def _wait(proc: subprocess.Popen, timeout_s: float | None) -> None:
    """Until the leader exits. TimeoutExpired past the time limit, Stopped once Stop is pressed."""
    deadline = None if timeout_s is None else time.monotonic() + timeout_s
    while True:
        left = None if deadline is None else deadline - time.monotonic()
        if left is not None and left <= 0:
            raise subprocess.TimeoutExpired(proc.args, timeout_s)
        try:
            proc.wait(timeout=STOP_POLL_S if left is None else min(STOP_POLL_S, left))
            return
        except subprocess.TimeoutExpired:
            check_stopped()


@dataclass(frozen=True)
class Limits:
    """setrlimit values for the child. macOS doesn't reliably enforce memory limits, so there's none here."""

    cpu_s: int
    nofile: int = 1024
    fsize_bytes: int = 512 * 1024 * 1024

    def apply(self) -> None:  # runs in the child between fork and exec
        for which, value in ((resource.RLIMIT_CPU, self.cpu_s), (resource.RLIMIT_FSIZE, self.fsize_bytes),
                             (resource.RLIMIT_CORE, 0)):
            resource.setrlimit(which, (value, value))
        _, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        n = self.nofile if hard == resource.RLIM_INFINITY else min(self.nofile, hard)
        resource.setrlimit(resource.RLIMIT_NOFILE, (n, n))


@dataclass(frozen=True)
class Completed:
    exit_code: int
    stdout_tail: str
    stderr_tail: str
    duration_s: float
    timed_out: bool


class Executor(Protocol):
    def __call__(self, argv: Sequence[str], *, cwd: Path, env: Mapping[str, str], timeout_s: float | None,
                 limits: Limits | None) -> Completed: ...


def _tail(f) -> str:
    size = f.seek(0, os.SEEK_END)
    f.seek(max(0, size - TAIL_BYTES))
    return f.read().decode("utf-8", errors="replace")


def _group_alive(pgid: int) -> bool:
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _signal_group(pgid: int, sig: int) -> None:
    try:
        os.killpg(pgid, sig)
    except (ProcessLookupError, PermissionError):
        pass


def _wait_gone(proc: subprocess.Popen, pgid: int, seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while True:
        proc.poll()  # reap the leader, so a zombie doesn't keep the group alive
        if proc.returncode is not None and not _group_alive(pgid):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.02)


def spawn(argv: Sequence[str], *, cwd: Path, env: Mapping[str, str], timeout_s: float | None,
          limits: Limits | None) -> Completed:
    check_stopped()
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        start = time.monotonic()
        proc = subprocess.Popen(list(argv), cwd=cwd, env=dict(env), stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                                start_new_session=True, close_fds=True,
                                preexec_fn=limits.apply if limits is not None else None)
        pgid, timed_out = proc.pid, False
        try:
            try:
                _wait(proc, timeout_s)
            except (subprocess.TimeoutExpired, Stopped) as e:
                timed_out = not isinstance(e, Stopped)
                _signal_group(pgid, signal.SIGTERM)
                if not _wait_gone(proc, pgid, TERM_GRACE_S):
                    _signal_group(pgid, signal.SIGKILL)
                if not timed_out:
                    raise
        finally:  # also on Ctrl-C: the child is in its own session, so it never saw the SIGINT
            _signal_group(pgid, signal.SIGKILL)
            gone = _wait_gone(proc, pgid, GONE_WAIT_S)
        duration = time.monotonic() - start
        if not gone:
            raise RunnerError(f"processes in group {pgid} survived SIGKILL; check with `pgrep -g {pgid}`")
        return Completed(proc.returncode, _tail(out), _tail(err), duration, timed_out)
