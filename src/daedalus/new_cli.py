"""``daedalus new <name> [folder]``: a new project from the terminal, and on a new computer everything the first one needs.

It's what "New project" on the page does (``core.beginning``), for somebody who has no page to open yet.
"""

from __future__ import annotations

import argparse
from typing import Callable

from daedalus.app import describe, newproject
from daedalus.core import beginning, firsttime
from daedalus.core.lifecycle import LifecycleError
from daedalus.core.registry import RegistryError
from daedalus.core.state import StateError, set_active
from daedalus.core.vaultio import CommitFailed


def main(argv: list[str] | None = None, out: Callable[[str], None] | None = None) -> int:
    out = out or (lambda s: print(s, flush=True))
    parser = argparse.ArgumentParser(prog="daedalus new", description="Start a new project.")
    parser.add_argument("name", help="what it's called")
    parser.add_argument("folder", nargs="?", default="", help="where it goes (default: ~/code/<name>)")
    parser.add_argument("--registry", help=argparse.SUPPRESS)
    parser.add_argument("--state", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        firsttime.prepare(args.registry)
        made = beginning.begin(args.name, args.folder, registry_path=args.registry, state_path=args.state)
        set_active(made.name, args.registry, args.state)
    except beginning.CantBegin as e:
        out(describe.cant_begin(e.why, **e.about))
        return 1
    except (LifecycleError, RegistryError, StateError, CommitFailed, OSError) as e:
        out(f"error: {e}")
        return 1
    out(describe.begun(made.name, newproject.short(made.place)))
    out(describe.FIRST_OPEN)
    return 0
