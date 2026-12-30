"""Where Daedalus keeps its own files: his home folder, or the folder ``DAEDALUS_HOME`` names in its place.

It's for a second, separate Daedalus on the same computer, such as the demo (``scripts/demo``): its own settings, vaults, records, copies and
environments, with none of the first one's projects. It's read once, as the program starts.

★ It has to be inside the home folder. The sandbox hides the home folder from what agents run, and nothing else would hide it.
"""

from __future__ import annotations

import os
from pathlib import Path

NAME = "DAEDALUS_HOME"


def root(value: str | None = None) -> Path:
    home, named = Path(os.path.expanduser("~")), os.environ.get(NAME, "") if value is None else value
    if not named.strip():
        return home
    named = os.path.expanduser(named.strip())
    at = Path(os.path.realpath(named))
    if not os.path.isabs(named) or Path(os.path.realpath(home)) not in at.parents:
        raise SystemExit(f"{NAME} has to be a folder inside your home folder, because that's what the sandbox hides from agents. It's {named!r}.")
    return at


def at(rel: str) -> Path:
    return root() / rel


__all__ = ["NAME", "at", "root"]
