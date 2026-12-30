"""The one place where something is kept between two visits: named values, as JSON.

It keeps what it's given and never looks inside.
"""

import json
import os
import tempfile
import threading
from pathlib import Path
from typing import Any

_lock = threading.Lock()


def folder() -> Path:
    return Path(os.environ.get("PLANNER_SHELF") or Path(tempfile.gettempdir()) / "larkhaven-trips")


def _file(name: str) -> Path:
    if not name.isidentifier():
        raise ValueError(f"not a name for the shelf: {name!r}")
    return folder() / f"{name}.json"


def get(name: str, default: Any = None) -> Any:
    try:
        return json.loads(_file(name).read_text("utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def put(name: str, value: Any) -> None:
    """All of it, or nothing: a page that's closed halfway leaves the old value."""
    target = _file(name)
    with _lock:
        target.parent.mkdir(parents=True, exist_ok=True)
        new = target.with_suffix(".new")
        new.write_text(json.dumps(value, ensure_ascii=False, indent=1), "utf-8")
        os.replace(new, target)
