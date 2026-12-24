"""``daedalus activity [project] [--follow]`` (commit 17a): the activity feed as sentences, one line an event.

Read-only. Without ``--follow`` it prints the last events and exits; with it, every new one until Ctrl-C.
"""

from __future__ import annotations

import argparse
import sqlite3
import time
from typing import Callable

from daedalus.app.describe import activity_line
from daedalus.core import activity
from daedalus.core.registry import RegistryError, load_registry
from daedalus.core.state import StateError, load_session

FOLLOW_S = 0.5


def main(argv: list[str] | None = None, *, out: Callable[[str], None] | None = None,
         sleep: Callable[[float], None] = time.sleep) -> int:
    out = out or (lambda s: print(s, flush=True))
    parser = argparse.ArgumentParser(prog="daedalus activity", description="What each agent is doing, as sentences.")
    parser.add_argument("project", nargs="?", help="the project (default: the active one)")
    parser.add_argument("--follow", action="store_true", help="keep printing new events until Ctrl-C")
    parser.add_argument("--registry", help=argparse.SUPPRESS)
    parser.add_argument("--state", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        project = args.project or load_session(args.registry, args.state).active
        if project not in load_registry(args.registry).projects:
            raise RegistryError(f"no project {project!r} in the registry")
    except (RegistryError, StateError) as e:
        out(f"error: {e}")
        return 2
    try:
        snap = activity.snapshot(project)
        for e in snap["events"]:
            out(activity_line(e))
        if not snap["events"] and not args.follow:
            out(f"nothing recorded for {project} yet")
        last = snap["last"]
        while args.follow:
            sleep(FOLLOW_S)
            try:
                fresh = activity.since(last, project)
            except sqlite3.OperationalError:  # busy: the next look has it
                continue
            for e in fresh:
                out(activity_line(e))
                last = e["id"]
    except KeyboardInterrupt:
        pass
    except sqlite3.Error as e:
        out(f"error: the activity feed can't be read: {e}")
        return 1
    return 0
