"""His requests to version control in his own words, each with what should come of it (commit 25a).

``test_version_requests.py`` plays them with what the real model answered when it was asked once (``recorded/version_replies.json``). To ask it
again, which costs a little: ``uv run pytest -n0 -m model``. ★ Never part of the suite.
"""

from __future__ import annotations

import hashlib
import json
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Any

HERE = Path(__file__).parent / "recorded"
REQUESTS, REPLIES = HERE / "version_requests.json", HERE / "version_replies.json"
NOW = datetime(2026, 12, 29, 12).timestamp()  # a Tuesday, noon: what "this week" and "yesterday" are counted from


COPIES = (("copy:mine", "Bus colours", "yours"), ("copy:mine-2", "Your own copy", "yours"))


def requests() -> list[dict[str, Any]]:
    return json.loads(REQUESTS.read_text())


def came_of_it(did: list[tuple[str, dict[str, Any]]], said: list[Any], handed: list[str], start: str) -> Any:
    """What really came of a request, in the same words as ``expect``."""
    from vc_help import WORLD

    from daedalus.app import describe
    from daedalus.core import versions

    if did:
        kind, what = did[-1]
        if kind == "undo":  # what it undid, by what that was about
            return [kind, next((",".join(a.keys) for a in versions.actions("alpha") if a.id == what.get("ref")), "the last")]
        at = {"step-plan:maps": "plan:maps", "s2": "step:own"}.get(what.get("ref", ""), "") if kind == "ask back" else ",".join(what.get("keys", ()))
        return [kind, at]
    if handed:
        return "hands over"
    if start:
        return f"remembers {start}"
    text = said[-1].text if said else ""
    if text == describe.VC_SETTING:
        return "his switch"
    if any(text == describe.vc_stands(kind, w[1], state) for w in WORLD for state in describe.VERSION_STATE if state != "yours" for kind in ("add", "out", "aside", "pickup")):
        return "says how it stands"
    if text == describe.VERSION_LEFT:
        return "leaves it"
    if said and said[-1].detail.get("model") or text in (describe.VC_FROM_RECORDS, describe.VC_QUIET_WEEK):
        return "answers"
    return "asks" if text.endswith("?") or said and said[-1].detail.get("choices") or "I can't tell which one you mean" in text or text.startswith("There's nothing") else f"says {text!r}"


def right(expect: Any, got: Any) -> bool:
    """"nothing": whatever it says, it did nothing."""
    return got in ("asks", "answers", "leaves it") if expect == "nothing" else got == expect


def prompts() -> str:
    """Which prompts the answers were given to: with others they prove nothing."""
    from daedalus.app import versioncontrol as vc

    return hashlib.sha256("".join((vc.UNDERSTAND, vc.WHICH, vc.ANSWER, vc.NO_TECHNICAL)).encode()).hexdigest()[:16]


def play(monkeypatch: Any, w: Any, one: dict[str, Any], model: Any) -> tuple[Any, list[Any]]:
    """One request, whole. ``model(real, system, user)``: the answer to one call, ``real`` being how it's really made. Returns what came of
    the request, and every message."""
    from vc_help import before, say, small_world, talking

    from daedalus.app import versioncontrol
    from daedalus.core import queue, versions

    with closing(queue.connect()) as con:  # ★ each on its own: nothing of the one before is known
        for t in ("version_says", "version_asks", "version_actions", "version_settings"):
            con.execute(f"DELETE FROM {t} WHERE project = 'alpha'")
    did = small_world(monkeypatch, NOW, COPIES if one.get("copies") else ())
    monkeypatch.setattr(versioncontrol, "_now", lambda: NOW)
    srv, vc, _ = talking(w)
    handed: list[str] = []
    vc.hand_over = lambda text: (handed.append(text), True)[1]
    monkeypatch.setattr(srv.app, "add_finished", lambda: [])
    before(monkeypatch, vc, one.get("before", ""))
    real = vc._call
    vc._call = lambda system, user: model(srv, real, system, user)
    said = say(vc, one["say"])
    return came_of_it(did, said, handed, versions.setting("alpha", "start")), said
