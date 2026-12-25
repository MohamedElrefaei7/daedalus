"""Working notes agents write themselves (commit 19c): concepts/, components/, and new logs, with no click.

★ Only the click is gone. A write is queued and applied like any proposal, in one breath: the path policy (its own, narrower
op, ``Op.WRITE_NOTE``), the edit scope, the draft checks, lint's link checks, the stale check, and one path-limited commit,
``agent(<role>)`` with the trailer. A refused one tells the agent why and leaves nothing waiting for Mohamed.
★ What an agent wrote is never precedent, and wherever a model reads it, it's marked (``mark``). Mohamed can undo each one.
"""

from __future__ import annotations

import difflib
import hashlib
from contextlib import closing
from dataclasses import dataclass
from typing import Any

from . import activity, queue
from .apply import Change, apply, apply_changes, repo_for
from .errors import DraftInvalid, ProposalError
from .messages import Place
from .policy import Op, authorize
from .session import Session
from .vaultio import write_lock

MAX_WRITES = 6  # per task
MAX_CHARS = 8_000  # per note
SOURCE = "deepseek"
FOLDERS = ("concepts/", "components/", "logs/")


@dataclass(frozen=True)
class Written:
    change_id: str
    project: str
    role: str
    run_id: str
    plan_run: str | None
    task: str | None
    after_sha256: str
    undone_at: str | None
    rel_path: str
    kind: str  # "create" or "edit"
    summary: str
    at: str


class NoteChanged(ProposalError):
    """The note isn't as the agent left it, so its write can't be undone by itself. ``diff``: from before it to now."""

    def __init__(self, message: str, diff: str) -> None:
        self.diff = diff
        super().__init__(message)


_COLS = ("w.change_id, w.project, w.role, w.run_id, w.plan_run, w.task, w.after_sha256, w.undone_at, p.rel_path, p.kind, "
         "p.summary, p.updated_at")


def _rows(where: str, args: tuple[Any, ...]) -> list[Written]:
    """Writes that landed, oldest first."""
    with closing(queue.connect()) as con:
        return [Written(*r) for r in con.execute(
            f"SELECT {_COLS} FROM note_writes w JOIN proposals p ON p.id = w.change_id WHERE p.status = 'applied' AND "
            f"{where} ORDER BY w.change_id", args)]


def writer(change_id: str) -> str | None:
    """The agent whose own write a proposal is, or None: a proposal like any other."""
    with closing(queue.connect()) as con:
        row = con.execute("SELECT role FROM note_writes WHERE change_id = ?", (change_id,)).fetchone()
    return row[0] if row else None


def by_agent(project: str, role: str) -> list[Written]:
    return _rows("w.project = ? AND w.role = ?", (project, role))


def last_writer(project: str, rel_path: str) -> str | None:
    """The agent whose write to a note is the latest that wasn't undone."""
    found = _rows("w.project = ? AND p.rel_path = ? AND w.undone_at IS NULL", (project, rel_path))
    return found[-1].role if found else None


def of_run(project: str, run_id: str) -> list[Written]:
    return _rows("w.project = ? AND w.run_id = ?", (project, run_id))


def in_plan(plan_run: str) -> list[Written]:
    return _rows("w.plan_run = ?", (plan_run,))


def _sha(text: str | bytes) -> str:
    return hashlib.sha256(text.encode("utf-8") if isinstance(text, str) else text).hexdigest()


# Writing -----------------------------------------------------------------------------------------------------

def _target(session: Session, place: Place, rel_path: str, *_a: Any, **_k: Any) -> tuple[str, str]:
    return "note", f"{session.active}:{rel_path}"


def _write(session: Session, place: Place, rel_path: str, content: str, summary: str, kind: str) -> Written:
    from . import tools

    if isinstance(content, str) and len(content) > MAX_CHARS:
        raise ProposalError(f"the note would be {len(content):,} characters, and a note may have at most {MAX_CHARS:,}. "
                            "Split it, and link the parts.")
    with write_lock():
        done = len(_rows("w.run_id = ?", (place.run_id,)))
        if done >= MAX_WRITES:
            raise ProposalError(f"you've written {done} notes in this task, which is the most. Say what else is worth "
                                "keeping when you report.")

        def record(con: Any, pid: str, final: str) -> None:  # in the proposal's own transaction: whose write it is
            con.execute("INSERT INTO note_writes (change_id, project, role, run_id, plan_run, task, after_sha256) VALUES "
                        "(?, ?, ?, ?, ?, ?, ?)", (pid, session.active, place.asker, place.run_id, place.plan_run, place.task,
                                                  _sha(final)))

        # The same draft checks as a proposal, and then the same apply.
        p = tools._propose(session, session.active, rel_path, content, SOURCE, summary, kind, server_created=True,
                           op=Op.WRITE_NOTE, on_insert=record)
        try:
            apply(session, p.id)
        except BaseException as e:
            queue.transition(p.id, "pending", "failed", reason=str(e))  # ★ never left waiting for Mohamed
            raise
    return _rows("w.change_id = ?", (p.id,))[0]


@activity.recorded("write_note", _target)
def write_note(session: Session, place: Place, rel_path: str, content: str, summary: str) -> Written:
    """A new note in concepts/, components/ or logs/, as a draft: its status is the server's, never the agent's."""
    from . import notes
    from .accept import set_frontmatter

    raw, _ = notes.split_frontmatter(content if isinstance(content, str) else "")
    fm, error = notes.load_frontmatter(raw) if raw else ({}, None)
    if raw and not error and "status" in fm:
        content = set_frontmatter(content, {"status": "draft"})
    return _write(session, place, rel_path, content, summary, "create")


@activity.recorded("edit_note", _target)
def edit_note(session: Session, place: Place, rel_path: str, old: str, new: str, summary: str) -> Written:
    """Replace one exact piece of a note. ★ It's found in the note as it is now, so nothing that changed since the agent read
    it is written over without the agent knowing."""
    auth = authorize(session.active_vault / rel_path, Op.WRITE_NOTE, session)
    with write_lock():  # from the read to the commit, so no other write comes between them
        try:
            text = auth.path.read_text("utf-8")
        except FileNotFoundError:
            raise ProposalError(f"{session.active}:{auth.rel} doesn't exist; write_note makes a new one") from None
        n = text.count(old) if old else 0
        if n != 1:
            raise ProposalError(f"`old` occurs {n} times in {session.active}:{auth.rel}, and it must occur exactly once. "
                                + ("Read the note again: it may have changed." if n == 0 else
                                   "Give more of the text around it."))
        return _write(session, place, rel_path, text.replace(old, new), summary, "edit")


# Undoing: Mohamed's own action ----------------------------------------------------------------------------------

def undo(session: Session, change_id: str) -> tuple[Written, str]:
    """★ Put back what was there before this one write, in one commit of that one path. If the note has changed since,
    nothing is written and the error carries the diff."""
    with write_lock():
        found = _rows("w.change_id = ? AND w.project = ?", (change_id, session.active))
        if not found:
            raise ProposalError(f"{change_id} isn't a note an agent wrote in {session.active}")
        w = found[0]
        if w.undone_at:
            raise ProposalError(f"{w.rel_path}: that write was undone already")
        before = queue.get(change_id).base_content  # None: the write made the note
        path = authorize(session.active_vault / w.rel_path, Op.UNDO_NOTE, session).path
        now = path.read_bytes() if path.is_file() else None
        if now is None or _sha(now) != w.after_sha256:
            raise NoteChanged(f"{session.active}:{w.rel_path} " + ("isn't there any more" if now is None else
                              "has changed since") + ", so this write can't be undone by itself. Nothing was written.",
                              _diff(w.rel_path, before or "", (now or b"").decode("utf-8", "replace")))
        sha = apply_changes(repo_for(session.registry, session.active), [Change(path, before, w.after_sha256)],
                            summary=f"undo: {w.summary} ({w.role} wrote it)"[:200])
        with closing(queue.connect()) as con:
            con.execute("UPDATE note_writes SET undone_at = ? WHERE change_id = ?", (activity.now(), change_id))
    return w, sha


def _diff(rel: str, a: str, b: str) -> str:
    return "".join(difflib.unified_diff(a.splitlines(keepends=True), b.splitlines(keepends=True),
                                        f"before the agent's write/{rel}", f"now/{rel}"))


# Whether Mohamed has checked it ----------------------------------------------------------------------------------

def checked_upto(project: str, rel_path: str) -> str:
    """The last of the agents' writes to a note that Mohamed had seen when he marked it checked, or ""."""
    with closing(queue.connect()) as con:
        return con.execute("SELECT COALESCE(MAX(upto), '') FROM note_checks WHERE project = ? AND rel_path = ?",
                           (project, rel_path)).fetchone()[0]


def unchecked(project: str, rel_path: str) -> Written | None:
    """★ The last write by an agent to this note that Mohamed hasn't checked, or None. Whoever wrote the note first, any
    agent's write makes it unchecked. Only his /checked clears it (``check``): not another agent's edit, nor his own."""
    with closing(queue.connect()) as con:
        row = con.execute(
            f"SELECT {_COLS} FROM note_writes w JOIN proposals p ON p.id = w.change_id WHERE w.project = ? AND p.rel_path = ? "
            "AND p.status = 'applied' AND w.undone_at IS NULL AND w.change_id > ? ORDER BY w.change_id DESC LIMIT 1",
            (project, rel_path, checked_upto(project, rel_path))).fetchone()
    return None if row is None else Written(*row)


def undoable(project: str, rel_path: str, data: bytes) -> Written | None:
    """An agent's write to this note that Undo can take back now: the last one, with the note as it left it."""
    found = _rows("w.project = ? AND p.rel_path = ? AND w.undone_at IS NULL", (project, rel_path))
    return found[-1] if found and found[-1].after_sha256 == _sha(data) else None


def check(session: Session, ref: str, seen: str | None = None) -> str:
    """★ Mohamed's own action: this note, as it is now, is checked. ``seen``: the start of the SHA-256 of the text he was
    shown; if the note isn't that any more, nothing is marked. A later write by an agent makes it unchecked again."""
    vault, _, rel = ref.rpartition(":")
    if (vault or session.active) != session.active:
        raise ProposalError(f"{ref} is in another vault; switch to it to mark its notes")
    with write_lock():
        auth = authorize(session.active_vault / rel, Op.READ, session)
        last = unchecked(session.active, auth.rel)
        if last is None:
            raise ProposalError(f"{session.active}:{auth.rel} has no change by an agent that you haven't checked")
        if seen is not None and not _sha(auth.path.read_bytes()).startswith(seen):
            raise ProposalError(f"{session.active}:{auth.rel} has changed since you opened it. Read it again; nothing was marked.")
        with closing(queue.connect()) as con:
            con.execute("INSERT INTO note_checks (project, rel_path, upto, sha256, checked_at) VALUES (?, ?, ?, ?, ?)",
                        (session.active, auth.rel, last.change_id, _sha(auth.path.read_bytes()), activity.now()))
    return f"{session.active}:{auth.rel}"


def mark(vault: str | None, rel_path: str) -> str | None:
    """★ The line that goes with such a note wherever a model reads it."""
    if vault is None or not rel_path.startswith(FOLDERS) or (w := unchecked(vault, rel_path)) is None:
        return None
    return (f"Written or changed by an agent ({w.role}), not checked by Mohamed. It isn't precedent: don't treat what it "
            "says as decided.")


__all__ = ["DraftInvalid", "MAX_CHARS", "MAX_WRITES", "NoteChanged", "Written", "by_agent", "check", "checked_upto", "edit_note", "in_plan", "mark",
           "unchecked", "undo", "undoable", "write_note", "writer"]
