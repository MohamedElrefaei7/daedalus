"""Process workers for the terminal tests (no pytest import, so a spawned child can load it)."""

from __future__ import annotations

from pathlib import Path


def reserve_race(state_root: str, i: int, results) -> None:
    import datetime as dt
    from decimal import Decimal

    from daedalus.core import queue
    from daedalus.terminal import ledger

    queue.STATE_ROOT = Path(state_root)
    try:
        ledger.reserve(session_id=f"racer-{i}", model="deepseek-flash",
                       when=dt.datetime(2026, 11, 25, 5, tzinfo=dt.timezone.utc), peak=False, input_tokens=1,
                       max_tokens=1, worst_case=Decimal("0.20"), daily_cap=3.0)
        results.put("ok")
    except ledger.CapExceeded:
        results.put("capped")
    except Exception as e:  # report, don't hang the parent
        results.put(f"error: {e!r}")


def reserve_and_die(state_root: str, sent: bool, results) -> None:
    import datetime as dt
    import os
    from decimal import Decimal

    from daedalus.core import queue
    from daedalus.terminal import ledger

    queue.STATE_ROOT = Path(state_root)
    row = ledger.reserve(session_id="dead", model="deepseek-flash",
                         when=dt.datetime(2026, 11, 25, 5, tzinfo=dt.timezone.utc), peak=False, input_tokens=1,
                         max_tokens=1, worst_case=Decimal("0.40"), daily_cap=3.0)
    if sent:
        ledger.sending(row)
    results.put("dying")
    results.close()
    results.join_thread()
    os._exit(0)  # no cleanup of any kind, as in a crash


def send_and_be_killed(state_root: str, registry: str, when: str) -> None:
    """A Daedalus that's killed while it sends: before the push begins, during it, or when it has just arrived."""
    import os
    import signal
    import threading

    from daedalus.core import queue
    from daedalus.core.registry import load_registry
    from daedalus.core.session import Session
    from daedalus.terminal import sending

    queue.STATE_ROOT = Path(state_root)
    sending.visibility = lambda _url: sending.UNKNOWN
    real, s = sending._net, Session(load_registry(registry), "alpha")

    def die() -> None:
        os.kill(os.getpid(), signal.SIGKILL)

    def net(repo, *args, **kw):
        if "push" not in args:
            return real(repo, *args, **kw)
        if when == "before":
            die()
        if when == "during":
            began = kw["began"]
            kw["began"] = lambda pid: (began(pid), threading.Timer(0.7, die).start())
        out = real(repo, *args, **kw)
        die()
        return out
    sending._net = net
    sending.send(s)


def spend_and_leave(state_root: str, when: str, dollars: str, results) -> None:
    """A Daedalus that spent money today, and was closed."""
    import datetime as dt
    from decimal import Decimal

    from daedalus.core import queue
    from daedalus.terminal import ledger

    queue.STATE_ROOT = Path(state_root)
    row = ledger.reserve(session_id="earlier", model="deepseek-flash", when=dt.datetime.fromisoformat(when), peak=False, input_tokens=1, max_tokens=1,
                         worst_case=Decimal(dollars), daily_cap=1.0)
    ledger.sending(row)
    results.put("ok")
