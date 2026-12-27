"""What a front end does once, as it starts: clear up after daedalus processes that died (commit 18a)."""

from __future__ import annotations

import logging

from daedalus.core import alive
from daedalus.sandbox import marks
from daedalus.terminal import claude, ledger

log = logging.getLogger("daedalus")


def reconcile() -> None:
    """★ End the commands and the Claude a crash left running, and give back the money reserved for requests that never left. A step
    that fails is logged and doesn't keep the front end from starting."""
    for what, step in (("stray processes ended", marks.reconcile), ("Claude processes ended", claude.reconcile),
                       ("unsent reservations removed", ledger.reconcile),
                       ("", alive.sweep)):
        try:
            if n := step():
                log.info("startup: %d %s", n, what)
        except Exception:  # noqa: BLE001
            log.exception("startup: %s failed", step.__module__)
