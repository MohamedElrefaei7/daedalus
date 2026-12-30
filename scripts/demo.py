"""Make the demo, or make it again from the same saved point: ``scripts/demo``.

Everything is in one folder, ``~/daedalus-demo`` or the one ``DAEDALUS_HOME`` names: the trip planner, its settings, its records and a shared
vault of its own. ★ It holds no activity. What the history, the notes and the graph show comes from what's done with it.

★ Only a folder this script made is ever emptied. What the demo spent today stays in its ledger, so starting over is no way round the daily cap.
"""

from __future__ import annotations

import datetime as dt
import os
import shutil
import sys
import tempfile
from pathlib import Path

from daedalus import places
from daedalus.core import activity, firsttime, lifecycle, queue, versions
from daedalus.core.beginning import CantBegin, who_commits
from daedalus.core.state import set_active
from daedalus.core.vaultio import commit_paths, git
from daedalus.sandbox import runner
from daedalus.terminal import checkup
from daedalus.web import server

NAME = "trip-planner"
MARK = ".daedalus-demo"
SOURCE = Path(__file__).parent / "demo-project"
START = "python -m planner"


def clear(root: Path) -> None:
    """The folder as it was before the first time, but for what the demo spent."""
    if os.path.lexists(root) and (not root.is_dir() or (any(root.iterdir()) and not (root / MARK).is_file())):
        raise SystemExit(f"{root} has something in it that isn't the demo, so nothing was touched. Name another folder with {places.NAME}.")
    root.mkdir(parents=True, exist_ok=True)
    fd = None
    if server.lock_path().exists():
        fd, _ = server.take_lock()
        if fd is None:
            raise SystemExit("The demo is open. Close it first (Ctrl-C where it was started), then run this again.")
    try:
        (root / MARK).write_text("Made by scripts/demo. Running that again empties this folder.\n", "utf-8")
        with tempfile.TemporaryDirectory(dir=root.parent, prefix=f".{root.name}-") as kept:
            for f in queue.STATE_ROOT.glob("ledger.sqlite*"):
                shutil.copy2(f, kept)
            for p in root.iterdir():
                if p.name != MARK:
                    shutil.rmtree(p) if p.is_dir() and not p.is_symlink() else p.unlink()
            queue.STATE_ROOT.mkdir(parents=True, exist_ok=True)
            for f in Path(kept).iterdir():
                shutil.copy2(f, queue.STATE_ROOT)
    finally:
        if fd is not None:
            os.close(fd)


def make(root: Path) -> None:
    firsttime.prepare()
    repo, notes = root / NAME, SOURCE / "vault"
    shutil.copytree(SOURCE, repo, ignore=shutil.ignore_patterns("vault", ".venv", "__pycache__", ".pytest_cache", ".DS_Store"))
    git(repo, "init", "-q", "-b", "main")
    files = sorted(p.name for p in repo.iterdir() if p.name != ".git")
    commit_paths(repo, files, ["The trip planner"], add=files)
    made = lifecycle.new_project(NAME, repo)
    today = dt.date.today().isoformat()
    for note in sorted(notes.rglob("*.md")):
        to = made.vault / note.relative_to(notes)
        to.parent.mkdir(parents=True, exist_ok=True)
        to.write_text(note.read_text("utf-8").replace("{{date}}", today), "utf-8")
    commit_paths(repo, ["vault"], ["The project's notes and its agents"], add=["vault"])


def main() -> int:
    root = places.root()
    if root == Path.home():
        raise SystemExit(f"{places.NAME} isn't set, so this would be your own Daedalus. Start it with scripts/demo.")
    try:
        root.parent.mkdir(parents=True, exist_ok=True)
        who_commits(root.parent)
    except CantBegin:
        raise SystemExit("Git doesn't know your name yet. Set user.name and user.email with git config, then run this again.") from None
    clear(root)
    with activity.mohamed():
        make(root)
        session = set_active(NAME)
        versions.set_setting(NAME, "start", START)  # what he'd type himself the first time he tries something
        versions.set_setting(NAME, "pages", "yes")
        found = checkup.look(session, runner.run, lambda text: print(text, flush=True))
    if bad := found.blocking():
        print("The demo isn't ready:", *(f"  {i.text}. {i.how}" for i in bad), sep="\n")
        return 1
    print(f"The demo is ready, in {root}. Open it with scripts/record.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
