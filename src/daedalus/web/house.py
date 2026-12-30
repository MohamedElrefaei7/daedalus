"""Every project he has opened since the server started (commit 26.0). Each has a room: a ``Server`` of its own, with its own conversation,
orchestrator, planner, version control and work. The tabs are in one of them at a time.

★ Switching moves the tabs and nothing else: what runs in the first project goes on there, and what it finishes, says or asks stays there. A room
never changes its project, so nothing in it can land in another one. What he sent from a page that still showed the other project is refused.
"""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import dataclasses
import logging
import threading
import time
from typing import TYPE_CHECKING, Any, Callable

from daedalus.app import describe, strip, waiting
from daedalus.app.state import switch_message
from daedalus.core import planruns
from daedalus.core.registry import RegistryError, load_registry
from daedalus.core.session import Session
from daedalus.core.state import set_active
from daedalus.terminal import prompts, trying

from . import protocol as p

if TYPE_CHECKING:
    from fastapi import WebSocket

    from .server import Server

log = logging.getLogger("daedalus.web")

LOOK_S = 3.0  # how often the other open projects are looked at, for the menu
FAR_S = 60.0  # and those he hasn't opened: nothing of theirs runs here
MOVE_S = 30.0


class House:
    def __init__(self, first: "Server") -> None:
        self.rooms: dict[str, "Server"] = {first.app.session.active: first}
        self.now = first  # ★ the one the tabs are in
        self.sockets: set["WebSocket"] = set()  # the tabs that are connected
        self.exit_reason: str | None = None
        self.on_exit: Callable[[], None] = lambda: None
        self.watches: Callable[["Server"], None] | None = None  # starts a new room's own watches, once the event loop runs
        self._switching = threading.Lock()
        self._far: dict[str, tuple[float, tuple[bool, int]]] = {}
        self.known: dict[str, tuple[bool, int]] = {}  # the other projects: (something runs, how much waits for him)

    @property
    def project(self) -> str:
        return self.now.app.session.active

    # Switching ------------------------------------------------------------------------------------------------------------

    def open(self, name: str) -> None:
        """From a worker thread: ``/vault``. The project's own room, made the first time."""
        with self._switching:
            here = self.now
            session = set_active(name, here.app.registry_path, here.app.state_path)
            room, first = self.rooms.get(name), name not in self.rooms
            if room is None:
                room = here.sibling(session)
                contextvars.Context().run(room.app.reconcile_plan_runs)  # what a Daedalus that died left in it
                self.rooms[name] = room
            else:
                room.pulled(session)
            if here.loop is not None:
                asyncio.run_coroutine_threadsafe(self._move(room), here.loop).result(MOVE_S)
            else:
                self.now = room
        said = switch_message(name, prompts.sources(room.app.session, room.app.agent.profile)) if first else describe.back_in(name)
        contextvars.Context().run(room.app.say, said, "bold")
        if first:
            room.run_job(lambda: None)  # finished work that was cut off before it went in

    async def _move(self, room: "Server") -> None:
        old = self.now
        if room is old:
            return
        live, tabs = old.live, list(old.tabs)
        for ws in tabs:
            old.detach(ws)
        room.start()
        if self.watches is not None:
            self.watches(room)
        self.known[old.app.session.active] = (old.working(), 0)
        self.now = room
        for ws in tabs:
            if ws in self.sockets:
                with contextlib.suppress(Exception):  # a tab that went away
                    await room.greet(ws, "live" if ws is live and room.live is None else "readonly")
            if ws not in self.sockets:
                room.detach(ws)

    def leave(self, ws: "WebSocket") -> None:
        self.sockets.discard(ws)
        for room in list(self.rooms.values()):
            if ws in room.tabs or room.live is ws:
                room.detach(ws)

    # The project menu -------------------------------------------------------------------------------------------------------

    def look(self) -> None:
        """★ From the records and from what really runs: whether each other project is at work, and what waits for him there."""
        try:
            registry = load_registry(self.now.app.registry_path)
        except RegistryError:
            return
        found = {}
        for name in registry.projects:
            if name == self.project:
                continue
            try:
                if (room := self.rooms.get(name)) is not None:
                    found[name] = (room.working(), int(room.agents_now()["waiting"]))
                    continue
                at, was = self._far.get(name, (0.0, (False, 0)))
                if not at or time.monotonic() - at > FAR_S:
                    s = Session(registry, name)
                    was = (any(r.status == "running" for r in planruns.runs(name)), strip.read(s, waiting.listed(s))["count"])
                    self._far[name] = (time.monotonic(), was)
                found[name] = was
            except Exception as e:  # noqa: BLE001 - a folder that's gone, or one that's changing: the next look has it
                log.debug("couldn't look at %s: %s", name, e)
                found[name] = self.known.get(name, (False, 0))
        self.known = found

    def projects(self) -> p.Projects:
        s = self.now.app.session
        try:
            names = sorted(load_registry(self.now.app.registry_path).projects)
        except RegistryError:
            names = [s.active]
        rows, others = [], {}
        for n in names:
            works, waits = self.known.get(n, (False, 0)) if n != s.active else (False, 0)
            rows.append({"name": n, "active": n == s.active, "pulled": n in s.pulled,
                         "note": describe.project_note(n == s.active, n in s.pulled, works, waits, n in self.rooms)})
            if waits:
                others[n] = waits
        return p.Projects(rows, sum(others.values()), describe.waits_elsewhere(others))

    async def watch(self) -> None:
        """The menu, for as long as a tab is open."""
        sent: dict[Any, dict] = {}
        while True:
            await asyncio.sleep(min(LOOK_S, self.now.watch_interval or LOOK_S))
            if not self.now.tabs:
                sent.clear()
                continue
            try:
                await asyncio.get_running_loop().run_in_executor(None, self.look)
                room, msg = self.now, self.projects().to_json()
                for ws in list(room.tabs):
                    if sent.get(ws) != msg:
                        sent[ws] = msg
                        with contextlib.suppress(Exception):  # a tab that went away; it detaches itself
                            await ws.send_json(msg)
            except Exception:  # noqa: BLE001 - never stop watching over one bad look
                log.exception("the other projects couldn't be looked at")

    # Idle and exit ----------------------------------------------------------------------------------------------------------------

    def idle_due(self) -> bool:
        """★ Never while something runs in any project, shown or not."""
        rooms = list(self.rooms.values())
        return not any(r.tabs or r.working() for r in rooms) and self.now.clock() - max(r.last_active for r in rooms) >= self.now.idle_s

    def wake(self) -> None:
        for room in list(self.rooms.values()):
            room.wake_feed()

    def request_exit(self, reason: str) -> None:
        if self.exit_reason is None:
            self.exit_reason = reason
            log.info("exit requested: %s", reason)
            # ★ Unanswered cards expire when the session ends or idles out: expiring is Cancel.
            for room in list(self.rooms.values()):
                room.desk.close_all("the session ended" if reason == "ended" else f"the server stopped ({reason})")
        self.on_exit()

    def close(self, timeout: float) -> None:
        """★ Everything he started ends, in every project: they're all told first, then waited for."""
        rooms = list(self.rooms.values())
        for room in rooms:
            room.closing = True
            room.ui.cancel()
        trying.stop_all()  # whatever he was trying
        for room in rooms:
            room.end_work(timeout)


def with_pulled(session: Session, new: Session) -> Session:
    """The same project, with what's pulled in now."""
    return dataclasses.replace(session, pulled=new.pulled)


__all__ = ["House", "with_pulled"]
