"""Finding every process a sandboxed run started, including those that left its process group.

A process that calls setsid(), or double-forks, leaves the group, gets launchd as its parent, and can change its
own arguments and environment, so none of those can find it again. ★ Its sandbox is the one thing it can't leave:
the kernel copies it to every child and no process can drop it. So each run's profile denies one mach service whose
name only that run has (its mark), and ``sandbox_check`` asks the kernel, for each of your processes, whether it is
denied that name. A process denied everything (another app's own sandbox) isn't ours, so a second name that no
profile mentions must be allowed.

``sandbox_check`` is in libSystem and is what Apple's own daemons and WebKit call, but Apple doesn't document it. So
``prove()`` starts a marked process and finds it, once per daedalus process, before the first run; if that ever
fails, nothing runs (fail closed).

A run's mark is a file in ``sandbox-runs/`` from before it starts until its processes are gone, so the next start can
end what a crash left running (``reconcile``).
"""

from __future__ import annotations

import contextlib
import ctypes
import os
import secrets
import signal
import subprocess
import time
from pathlib import Path

from ..core import alive, queue
from .errors import RunnerError, SandboxUnavailable

PREFIX = "daedalus.run."
UNMARKED = "daedalus.not-a-mark"  # no profile names it: denied only where everything is
GONE_WAIT_S = 3.0
_NAME, _NO_REPORT = 2, 0x40000000  # sandbox_check's filter type and flag (sandbox.h's private half)
_UID_ONLY = 4  # libproc's PROC_UID_ONLY
PROFILE = '(version 1)(allow default)(deny mach-lookup (global-name (param "MARK")))'

_lib = ctypes.CDLL("/usr/lib/libSystem.dylib", use_errno=True)


def new() -> str:
    """A new run's mark, on file until ``done``."""
    mark = f"{alive.me()}.{secrets.token_hex(8)}"
    folder = queue.STATE_ROOT / "sandbox-runs"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / mark).touch(mode=0o600)
    return PREFIX + mark


def done(mark: str) -> None:
    with contextlib.suppress(FileNotFoundError):
        (queue.STATE_ROOT / "sandbox-runs" / mark.removeprefix(PREFIX)).unlink()


def _my_pids() -> list[int]:
    size = _lib.proc_listpids(_UID_ONLY, os.getuid(), None, 0)
    room = (ctypes.c_int * (max(size, 0) // 4 + 256))()
    got = _lib.proc_listpids(_UID_ONLY, os.getuid(), room, ctypes.sizeof(room))
    if got <= 0:
        raise RunnerError("couldn't list your processes")
    return [p for p in room[:got // 4] if p > 0]


def _denied(pid: int, name: str) -> bool:
    fn = _lib.sandbox_check
    fn.restype, fn.argtypes = ctypes.c_int, [ctypes.c_int, ctypes.c_char_p, ctypes.c_int]  # the name is variadic
    return fn(pid, b"mach-lookup", _NAME | _NO_REPORT, ctypes.c_char_p(name.encode())) == 1


def find(mark: str) -> list[int]:
    """The pids of every live process in the run ``mark`` names."""
    return [p for p in _my_pids() if _denied(p, mark) and not _denied(p, UNMARKED)]


def kill(mark: str, wait_s: float = GONE_WAIT_S) -> int:
    """SIGKILL everything in the run, again until a scan finds nothing (it may be forking). Returns how many."""
    deadline = time.monotonic() + wait_s
    killed: set[int] = set()
    while found := find(mark):
        for pid in found:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.kill(pid, signal.SIGKILL)
        killed.update(found)
        if time.monotonic() >= deadline:
            raise RunnerError(f"processes {', '.join(map(str, found))} of a sandboxed run survived SIGKILL")
        time.sleep(0.01)
    return len(killed)


def prove(sandbox_exec: str) -> None:
    """★ Start a marked process and find it, or refuse to run anything."""
    mark = PREFIX + "proof." + secrets.token_hex(8)
    proc = subprocess.Popen([sandbox_exec, "-p", PROFILE, "-D", f"MARK={mark}", "/bin/sleep", "10"],
                            env={"PATH": "/usr/bin:/bin"}, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        deadline = time.monotonic() + 3
        while find(mark) != [proc.pid]:
            if time.monotonic() >= deadline or proc.poll() is not None:
                raise SandboxUnavailable("this macOS doesn't let Daedalus find a command's stray processes, so it "
                                         "couldn't stop them; it won't run commands")
            time.sleep(0.01)
    except AttributeError as e:  # the function is gone from libSystem
        raise SandboxUnavailable(f"this macOS has no {e}, so a command's stray processes couldn't be found") from None
    finally:
        proc.kill()
        proc.wait()


def reconcile() -> int:
    """At startup: end what dead daedalus processes' runs left running. Another live process's runs are its own."""
    folder, killed = queue.STATE_ROOT / "sandbox-runs", 0
    for path in sorted(folder.glob("*")) if folder.is_dir() else []:
        if alive.is_dead(path.name.partition(".")[0]):
            killed += kill(PREFIX + path.name)
            path.unlink(missing_ok=True)
    return killed


__all__ = ["done", "find", "kill", "new", "prove", "reconcile"]
