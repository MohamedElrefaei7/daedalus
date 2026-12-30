"""What this computer still needs before anything can be planned or built: DeepSeek's key, and Claude Code signed in.

★ The page opens without them and says so in plain words (the strip above the graph, and the first rows of Setup). Nothing is asked of either
service to find out: the key is looked for in the Keychain, and ``claude auth status`` is asked on this computer, once at the start and again
when he presses Check again.
"""

from __future__ import annotations

import logging
import threading
from typing import Any, Callable

from daedalus.terminal import claude
from daedalus.terminal.deepseek import DeepSeek

from . import describe

log = logging.getLogger("daedalus.app")

KEY, CLAUDE = "key", "claude"
OF_CLAUDE = ("missing", "signed_out", "not_his_plan")
_claude: str | None = None  # None: not known. "": signed in. Otherwise a key of describe.PLANNING_PAUSED


def ask_claude() -> str:
    try:
        claude.signed_in(claude.program())
    except claude.ClaudeStopped as e:
        return e.why
    return ""


def look(ds: DeepSeek) -> None:
    ds.look_for_key()
    heard(ask_claude())


def heard(why: str = "") -> None:
    """Planning found out by itself."""
    global _claude
    _claude = why


def start(ds: DeepSeek, then: Callable[[], None] = lambda: None) -> threading.Thread:
    """In the background, so the page never waits for it."""
    def work() -> None:
        look(ds)
        then()

    t = threading.Thread(target=work, name="daedalus-ready", daemon=True)
    t.start()
    return t


def missing(ds: DeepSeek) -> list[dict[str, str]]:
    """What isn't there, by what was last found: {what, name, how}. ★ What isn't known yet isn't said."""
    lacks = [*([] if ds.has_key else [(KEY, "no_key")]), *([(CLAUDE, _claude)] if _claude else [])]
    return [{"what": what, "name": describe.PLANNING_PAUSED[why][0], "how": describe.PLANNING_PAUSED[why][1]} for what, why in lacks]


def rows(ds: DeepSeek) -> list[dict[str, Any]]:
    """The same, as the first rows of the checkup's list."""
    return [{"key": m["what"], "agent": "", "state": "problem", "mark": describe.SETUP_MARKS["problem"], "text": m["name"], "how": m["how"], "do": "",
             "do_label": "", "note": "", "owns": "", "better": False} for m in missing(ds)]


__all__ = ["CLAUDE", "KEY", "OF_CLAUDE", "ask_claude", "heard", "look", "missing", "rows", "start"]
