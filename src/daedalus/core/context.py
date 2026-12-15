"""Context sets (commit 13): what Mohamed checks in for Claude to read first, in one call.

A set belongs to one project. Each entry is a vault note (resolved like a link,
stored as vault:rel_path) or a code path in the project's checkout: a file, or
a directory meaning every tracked file under it (stored with a trailing "/").
Sets are state, not knowledge, so they live in the queue database
(context_sets, context_active), never in a vault.

★ The set is a soft boundary. Claude may read beyond it, but daedalus-mcp
(the Reader below) requires a stated reason for every read outside the set,
logs every read (context_reads), and warns once the outside reads in a read
window pass the exploration budget. The server, not Claude, records what was
read, so a plan's context_used, and the rule that a plan can't change a file
nobody read, rest on that log.

A read window runs from the latest read_context call, or from the server
starting, whichever is later, per project. One daedalus-mcp process can serve
several Claude conversations, so a window can mix reads from more than one of
them; that isn't solved here.
"""

from __future__ import annotations

import json
import os
import re
from contextlib import closing
from dataclasses import dataclass, field
from typing import Any, Iterable

from . import index, notes, queue, tools
from .links import link_scope, resolve
from .policy import Op, PolicyError, authorize, hidden, model_facing, secret_match
from .registry import SHARED_NAME
from .session import Area, Session

KINDS = queue.CONTEXT_KINDS  # ("note", "code")
HARD_CAP = 100_000  # read_context returns at most this many characters; anything over is omitted whole, by name
MAX_WHERE_IS = 30
SET_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
BINARY_SNIFF = 8192


class ContextError(ValueError):
    """A set entry or a read the boundary refuses; the message says why and what to do."""


@dataclass(frozen=True)
class Entry:
    kind: str  # "note" or "code"
    path: str  # a note: "vault:rel_path.md"; code: repo-relative, a directory ending in "/"

    @property
    def is_dir(self) -> bool:
        return self.kind == "code" and self.path.endswith("/")

    def as_dict(self) -> dict[str, str]:
        return {"kind": self.kind, "path": self.path}


def order(e: Entry) -> tuple[int, str]:
    """★ The stable order: notes, then code, each sorted by path."""
    return (0 if e.kind == "note" else 1, e.path)




def _refused(e: PolicyError) -> str:
    return f"refused by rule {e.rule}: {e.reason}"


# The store ----------------------------------------------------------------------------------

@dataclass(frozen=True)
class ActiveSet:
    project: str
    entries: tuple[Entry, ...]
    name: str | None  # the saved set it was last loaded from or saved as
    updated_at: str | None


def _dump(entries: Iterable[Entry]) -> str:
    return json.dumps([e.as_dict() for e in sorted(set(entries), key=order)])


def _load(text: str) -> tuple[Entry, ...]:
    return tuple(sorted({Entry(d["kind"], d["path"]) for d in json.loads(text)}, key=order))


def active(project: str) -> ActiveSet:
    with closing(queue.connect()) as con:
        row = con.execute("SELECT entries, name, updated_at FROM context_active WHERE project = ?",
                          (project,)).fetchone()
    if row is None:
        return ActiveSet(project, (), None, None)
    return ActiveSet(project, _load(row[0]), row[1], row[2])


def _put(project: str, entries: Iterable[Entry], name: str | None) -> ActiveSet:
    with closing(queue.connect()) as con:
        con.execute("INSERT INTO context_active (project, entries, name, updated_at) VALUES (?, ?, ?, ?) "
                    "ON CONFLICT (project) DO UPDATE SET entries = excluded.entries, name = excluded.name, "
                    "updated_at = excluded.updated_at", (project, _dump(entries), name, queue._now()))
    return active(project)


def saved(project: str) -> list[tuple[str, tuple[Entry, ...], str]]:
    with closing(queue.connect()) as con:
        rows = con.execute("SELECT name, entries, updated_at FROM context_sets WHERE project = ? ORDER BY name",
                           (project,)).fetchall()
    return [(n, _load(e), u) for n, e, u in rows]


def _check_name(name: str) -> str:
    name = (name or "").strip()
    if not SET_NAME.fullmatch(name):
        raise ContextError(f"set name {name!r}: letters, digits, '-' or '_', at most 64, starting with a letter or digit")
    return name


def save(project: str, name: str) -> tuple[ActiveSet, bool]:
    """Save the active set under ``name`` (replacing a saved set of that name). Returns (active set, replaced)."""
    name = _check_name(name)
    current = active(project)
    with closing(queue.connect()) as con:
        replaced = con.execute("SELECT 1 FROM context_sets WHERE project = ? AND name = ?",
                               (project, name)).fetchone() is not None
        con.execute("INSERT INTO context_sets (project, name, entries, updated_at) VALUES (?, ?, ?, ?) "
                    "ON CONFLICT (project, name) DO UPDATE SET entries = excluded.entries, "
                    "updated_at = excluded.updated_at", (project, name, _dump(current.entries), queue._now()))
    return _put(project, current.entries, name), replaced


def use(project: str, name: str) -> ActiveSet:
    name = _check_name(name)
    for n, entries, _ in saved(project):
        if n == name:
            return _put(project, entries, name)
    known = ", ".join(n for n, _, _ in saved(project)) or "none saved yet"
    raise ContextError(f"no saved set {name!r} for {project} (saved: {known})")


def clear(project: str) -> ActiveSet:
    return _put(project, (), None)


# Entries: resolved and checked when they're added ------------------------------------------------

def _clean_rel(raw: str) -> str:
    p = raw.strip().replace("\\", "/")
    if not p or p.startswith("/") or os.path.isabs(p):
        raise ContextError(f"{raw!r}: a code path is relative to the project's checkout")
    parts = [s for s in p.split("/") if s not in ("", ".")]
    if ".." in parts:
        raise ContextError(f"{raw!r} escapes the checkout with '..'")
    if not parts:
        raise ContextError(f"{raw!r}: name a file or a folder, not the whole checkout")
    return "/".join(parts)


def _vault_dir(session: Session) -> str:
    return tools._vault_rel(session)


def _under_vault(session: Session, rel: str) -> bool:
    v = _vault_dir(session).casefold()
    r = rel.casefold()
    return r == v or r.startswith(v + "/")


def dir_files(session: Session, rel_dir: str) -> tuple[list[str], list[dict[str, str]]]:
    """Every tracked file under ``rel_dir`` in the checkout that Claude may read, and the ones skipped (why)."""
    claude = model_facing(session)
    repo = session.active_repo
    out = tools.git(repo, "--literal-pathspecs", "ls-files", "-z", "--cached", "--", rel_dir.rstrip("/"))
    files, skipped = [], []
    for rel in sorted({p for p in out.split("\0") if p}):
        if _under_vault(session, rel):
            continue
        hit = secret_match(rel)
        if hit is not None:
            skipped.append({"path": rel, "why": f"'{hit[0]}' matches the secrets deny list ({hit[1]})"})
            continue
        try:
            auth = authorize(repo / rel, Op.READ, claude)
        except PolicyError as e:
            skipped.append({"path": rel, "why": _refused(e)})
            continue
        if not auth.path.is_file():
            skipped.append({"path": rel, "why": "tracked, but missing from the checkout"})
            continue
        files.append(rel)
    return files, skipped


@dataclass
class Resolved:
    entry: Entry
    skipped: list[dict[str, str]] = field(default_factory=list)


def _code_entry(session: Session, raw: str) -> Resolved:
    rel = _clean_rel(raw)
    if _under_vault(session, rel):
        inner = rel[len(_vault_dir(session)) + 1:] or "<note>"
        raise ContextError(f"{raw!r} is under the checkout's {_vault_dir(session)}/: vault notes go in as notes "
                           f"(e.g. {inner.removesuffix('.md')})")
    try:
        auth = authorize(session.active_repo / rel, Op.READ, model_facing(session))
    except PolicyError as e:
        raise ContextError(f"{raw!r}: {_refused(e)}") from None
    if auth.area is not Area.ACTIVE_REPO:
        raise ContextError(f"{raw!r} isn't code in {session.active}'s checkout ({auth.area.value})")
    if not os.path.lexists(auth.path):
        raise ContextError(f"{raw!r} doesn't exist in {session.active}'s checkout")
    if auth.path.is_dir():
        files, skipped = dir_files(session, auth.rel)
        if not files:
            raise ContextError(f"{raw!r} is a folder with no tracked file Claude may read")
        return Resolved(Entry("code", auth.rel.rstrip("/") + "/"), skipped)
    if not auth.path.is_file():
        raise ContextError(f"{raw!r} isn't a regular file")
    return Resolved(Entry("code", auth.rel))


def _note_entry(session: Session, raw: str) -> Resolved:
    claude = model_facing(session)
    try:
        m = tools.resolve_ref(claude, raw)  # ambiguous entries are refused, as with links
        auth = authorize(session.vault_root(m.vault) / m.rel_path, Op.READ, claude)
    except PolicyError as e:
        raise ContextError(f"{raw!r}: {_refused(e)}") from None
    except tools.RefError as e:
        raise ContextError(str(e)) from None
    if not auth.rel.casefold().endswith(".md") or not auth.path.is_file():
        raise ContextError(f"{raw!r}: {m.vault}:{m.rel_path} isn't a note in the vault")
    return Resolved(Entry("note", f"{auth.vault}:{auth.rel}"))


def resolve_entry(session: Session, raw: str) -> Resolved:
    """One entry, checked: it exists, READ allows it, it's not under .git, .obsidian, or (as code) vault/, and
    it's not on the secrets deny list."""
    raw = (raw or "").strip()
    if not raw:
        raise ContextError("an empty entry names nothing")
    vault, sep, _ = raw.partition(":")
    if sep and vault in {name for name, _ in session.scope}:
        return _note_entry(session, raw)
    if raw.startswith("[["):
        return _note_entry(session, raw)
    rel = _clean_rel(raw)  # an absolute path or '..' is refused here: no note ref has either
    # A path on the secrets list is refused as such, whether or not it exists: on a case-sensitive filesystem
    # 'KEYS/SERVER.PEM' may not exist, and "matches no file" would hide why it can never be added.
    if (os.path.lexists(session.active_repo / rel) or _under_vault(session, rel) or secret_match(rel)
                            or any(s.casefold() in (".git", ".obsidian") for s in rel.split("/"))):
        return _code_entry(session, raw)
    try:
        return _note_entry(session, raw)
    except ContextError as e:
        if "matches no note" in str(e):
            raise ContextError(f"{raw!r} matches no note in scope and no file in {session.active}'s checkout") from None
        raise


@dataclass
class Changed:
    active: ActiveSet
    added: list[Entry] = field(default_factory=list)
    already: list[Entry] = field(default_factory=list)
    removed: list[Entry] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    skipped: list[dict[str, str]] = field(default_factory=list)  # files a directory entry leaves out, and why
    expanded: list[str] = field(default_factory=list)  # paths unchecked inside a directory entry (``remove``)


def note_code_paths(session: Session, note_path: str) -> list[str]:
    vault, _, rel = note_path.partition(":")
    text = authorize(session.vault_root(vault) / rel, Op.READ, model_facing(session)).path.read_text("utf-8")
    return tools.code_links(text)


def add(session: Session, raws: Iterable[str], with_code: bool = False) -> Changed:
    """Add entries to the project's active set. ★ All or nothing: if any entry is refused, nothing is added and
    every refusal is in the error. With ``with_code``, a note's code: paths are added too; any that can't be
    (not there yet, on the deny list, ...) are listed as skipped, never refused."""
    resolved: list[Resolved] = []
    errors: list[str] = []
    for raw in raws:
        try:
            resolved.append(resolve_entry(session, raw))
        except ContextError as e:
            errors.append(str(e))
    if errors:
        raise ContextError("nothing was added:\n  " + "\n  ".join(errors))
    if not resolved:
        raise ContextError("name at least one note or code path")
    skipped: list[dict[str, str]] = []
    if with_code:
        for r in list(resolved):
            if r.entry.kind != "note":
                continue
            for p in note_code_paths(session, r.entry.path):
                try:
                    code = _code_entry(session, p)
                except ContextError as e:
                    skipped.append({"path": p, "why": f"code: of {r.entry.path}: {e}"})
                    continue
                resolved.append(code)
    current = active(session.active)
    have = set(current.entries)
    out = Changed(current)
    for r in resolved:
        skipped += r.skipped
        if r.entry in have:
            if r.entry not in out.already and r.entry not in out.added:
                out.already.append(r.entry)
        else:
            have.add(r.entry)
            out.added.append(r.entry)
    out.active = _put(session.active, have, current.name) if out.added else current
    out.skipped = skipped
    return out


def remove(session: Session, raws: Iterable[str]) -> Changed:
    """Take entries out of the set. ★ A code path that isn't an entry itself but sits under a directory entry
    (unchecking one file of a checked folder) expands that entry: it's replaced by explicit entries for every
    sibling at each level down to the path, so everything else stays in the set (``expand``). It's one write,
    checked first: the files the new set stands for must be exactly the old ones minus the path's."""
    current = active(session.active)
    have = list(current.entries)
    out = Changed(current)
    for raw in raws:
        found = _match_existing(session, have, raw)
        if found is not None:
            have.remove(found)
            out.removed.append(found)
            continue
        target = _covered_code(session, have, raw)
        if target is None:
            out.missing.append(raw)
            continue
        before = covered_files(session, have)
        have, gone, added = expand(session, have, target)
        lost = {target.rstrip("/")} if not target.endswith("/") else set(dir_files(session, target)[0])
        after = covered_files(session, have)
        if after != before - lost:  # ★ the set check: an expansion never drops (or adds) anything else
            dropped = sorted(before - lost - after)
            raise ContextError(f"unchecking {target} would change more than it: "
                               + (f"it would drop {', '.join(dropped)}" if dropped else "the set would grow")
                               + ". Nothing was changed.")
        out.removed += gone
        out.added += added
        out.expanded.append(target)
    out.active = _put(session.active, have, current.name) if (out.removed or out.added) else current
    return out


def _covered_code(session: Session, have: list[Entry], raw: str) -> str | None:
    """``raw`` as a checkout path a directory entry covers (a folder ends in "/"), or None."""
    try:
        rel = _clean_rel(raw)
    except ContextError:
        return None
    is_dir = raw.strip().endswith("/") or (session.active_repo / rel).is_dir()
    target = rel + "/" if is_dir else rel
    return target if any(e.is_dir and target.startswith(e.path) and target != e.path for e in have) else None


def expand(session: Session, have: list[Entry], target: str) -> tuple[list[Entry], list[Entry], list[Entry]]:
    """Replace every directory entry covering ``target`` with its children, level by level down to ``target``,
    leaving ``target`` itself out. Returns (the new entries, the entries removed, the entries added)."""
    entries = list(have)
    gone: list[Entry] = []
    added: list[Entry] = []
    while True:
        cover = next((e for e in entries if e.kind == "code" and (e.path == target or
                                                                 (e.is_dir and target.startswith(e.path)))), None)
        if cover is None:
            return entries, gone, added
        entries.remove(cover)
        gone.append(cover)
        if cover.path == target:
            continue
        files, _ = dir_files(session, cover.path)
        level = cover.path  # walk down from the covering folder to the target, keeping every sibling
        while target.startswith(level) and target != level:
            step = target[len(level):].split("/", 1)[0]
            here = level + step + ("/" if target[len(level) + len(step):].startswith("/") else "")
            kids: set[str] = set()
            for f in files:
                if f.startswith(level):
                    head, slash, _ = f[len(level):].partition("/")
                    kids.add(level + head + ("/" if slash else ""))
            for kid in sorted(kids - {here}):
                e = Entry("code", kid)
                if e not in entries:
                    entries.append(e)
                    added.append(e)
            if not here.endswith("/"):
                break
            level = here


def covered_files(session: Session, entries: Iterable[Entry]) -> set[str]:
    """Every file the entries stand for: notes as themselves, folders expanded to the files Claude may read."""
    out: set[str] = set()
    for e in entries:
        if e.is_dir:
            out.update(dir_files(session, e.path)[0])
        else:
            out.add(e.path)
    return out


def _match_existing(session: Session, have: list[Entry], raw: str) -> Entry | None:
    raw = raw.strip()
    for e in have:
        if raw in (e.path, e.path.rstrip("/")):
            return e
        if e.kind == "note":
            rel = e.path.partition(":")[2]
            if raw in (rel, rel.removesuffix(".md"), rel.removesuffix(".md").rsplit("/", 1)[-1]):
                return e
    try:
        entry = resolve_entry(session, raw).entry
    except ContextError:
        return None
    return entry if entry in have else None


# Contents --------------------------------------------------------------------------------------

def note_text(session: Session, note_path: str) -> str:
    vault, _, rel = note_path.partition(":")
    return authorize(session.vault_root(vault) / rel, Op.READ, model_facing(session)).path.read_text("utf-8")


def code_text(session: Session, rel: str) -> str:
    auth = authorize(session.active_repo / rel, Op.READ, model_facing(session))
    if auth.area is not Area.ACTIVE_REPO:
        raise ContextError(f"{rel} isn't code in the checkout")
    data = auth.path.read_bytes()
    if b"\0" in data[:BINARY_SNIFF]:
        raise ContextError(f"{rel} looks binary, so it isn't returned")
    return data.decode("utf-8", errors="replace")


@dataclass
class Item:
    """One file an entry stands for, with its text or why it can't be read."""
    entry: Entry
    kind: str
    path: str
    text: str | None
    problem: str | None = None


def items(session: Session, entries: Iterable[Entry]) -> tuple[list[Item], list[dict[str, str]]]:
    """Every file the entries stand for, in the stable order (a directory expanded, its files sorted), and the
    files a directory leaves out (secrets, vanished) with why."""
    out: list[Item] = []
    skipped: list[dict[str, str]] = []
    for e in sorted(entries, key=order):
        if e.kind == "note":
            paths = [e.path]
        elif e.is_dir:
            paths, skip = dir_files(session, e.path)
            skipped += skip
        else:
            paths = [e.path]
        for p in paths:
            try:
                text = note_text(session, p) if e.kind == "note" else code_text(session, p)
                out.append(Item(e, e.kind, p, text))
            except PolicyError as err:
                out.append(Item(e, e.kind, p, None, _refused(err)))
            except (OSError, UnicodeDecodeError, ContextError, KeyError) as err:
                why = "it no longer exists" if isinstance(err, FileNotFoundError) else (
                    "its vault isn't in this session" if isinstance(err, KeyError) else str(err))
                out.append(Item(e, e.kind, p, None, why))
    return out, skipped


@dataclass(frozen=True)
class Size:
    entry: Entry
    chars: int
    files: int
    problems: tuple[str, ...]


def sizes(session: Session, entries: Iterable[Entry]) -> tuple[list[Size], list[dict[str, str]]]:
    found, skipped = items(session, entries)
    out = []
    for e in sorted(entries, key=order):
        mine = [i for i in found if i.entry == e]
        out.append(Size(e, sum(len(i.text) for i in mine if i.text is not None),
                        sum(1 for i in mine if i.text is not None),
                        tuple(f"{i.path}: {i.problem}" for i in mine if i.problem)))
    return out, skipped


def tokens(chars: int) -> int:
    """≈ tokens: characters ÷ 4, an estimate, always labelled ≈."""
    return round(chars / 4)


def in_set(entries: Iterable[Entry], kind: str, target: str) -> bool:
    for e in entries:
        if e.kind != kind:
            continue
        if e.path == target or (e.is_dir and target.startswith(e.path)):
            return True
    return False


# The read log and read windows -------------------------------------------------------------------

def open_window(project: str, opened_by: str, opened_at: str | None = None) -> str:
    wid = queue.new_id()
    with closing(queue.connect()) as con:
        con.execute("INSERT INTO context_windows (id, project, opened_by, opened_at, pid) VALUES (?, ?, ?, ?, ?)",
                    (wid, project, opened_by, opened_at or queue._now(), os.getpid()))
    return wid


def log_read(project: str, window_id: str, kind: str, target: str, tool: str, in_set_: bool, reason: str | None,
             chars: int) -> None:
    with closing(queue.connect()) as con:
        con.execute("INSERT INTO context_reads (project, window_id, kind, target, tool, in_set, reason, chars, "
                    "read_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (project, window_id, kind, target, tool, int(bool(in_set_)), reason, int(chars), queue._now()))


def log_refused(project: str, window_id: str, kind: str, target: str, tool: str, in_set_: bool,
                reason: str | None, refusal: str) -> None:
    """★ A refused read: what was asked for, the reason given (if any), and why it was refused. No content and no
    size, because nothing was read (chars is 0, and a CHECK in the queue holds it there)."""
    with closing(queue.connect()) as con:
        con.execute("INSERT INTO context_reads (project, window_id, kind, target, tool, in_set, reason, chars, "
                    "read_at, refused, refusal) VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, 1, ?)",
                    (project, window_id, kind, target, tool, int(bool(in_set_)), reason, queue._now(), refusal))


@dataclass(frozen=True)
class Read:
    kind: str
    target: str
    tool: str
    in_set: bool
    reason: str | None
    chars: int
    read_at: str
    refused: bool = False
    refusal: str | None = None


def reads(project: str, window_id: str, *, refused: bool | None = False) -> list[Read]:
    """★ Only this project's reads in this window: another project's window never counts. By default only the
    reads that happened; refused=True gives only the refused ones, None both. A refused read never counts toward
    the budget, context_used, or the read-before-plan rule, since nothing was read."""
    with closing(queue.connect()) as con:
        rows = con.execute("SELECT kind, target, tool, in_set, reason, chars, read_at, refused, refusal "
                           "FROM context_reads WHERE project = ? AND window_id = ? ORDER BY id",
                           (project, window_id)).fetchall()
    out = [Read(k, t, tool, bool(i), r, c, at, bool(x), why) for k, t, tool, i, r, c, at, x, why in rows]
    return out if refused is None else [r for r in out if r.refused == refused]


def refused_reads(project: str, window_id: str) -> list[dict[str, Any]]:
    """The window's refused reads, in order: what was asked for, by which tool, why it was refused, and any reason
    Claude gave. A plan records these (server-set, beside context_used) and /diff shows them."""
    out = []
    for r in reads(project, window_id, refused=True):
        item: dict[str, Any] = {"note": r.target} if r.kind == "note" else {"path": r.target}
        item["tool"] = r.tool
        item["refusal"] = r.refusal
        if r.reason:
            item["reason"] = r.reason
        out.append(item)
    return out


@dataclass(frozen=True)
class Window:
    id: str
    project: str
    opened_by: str
    opened_at: str
    pid: int


def latest_window(project: str) -> Window | None:
    """The window with the latest read (or refused read) in it, else the latest opened: what /context log and
    adopt show."""
    with closing(queue.connect()) as con:
        row = con.execute(
            "SELECT w.id, w.project, w.opened_by, w.opened_at, w.pid FROM context_windows w "
            "LEFT JOIN context_reads r ON r.window_id = w.id AND r.project = w.project WHERE w.project = ? "
            "GROUP BY w.id ORDER BY MAX(COALESCE(r.read_at, w.opened_at), w.opened_at) DESC, w.rowid DESC LIMIT 1",
            (project,)).fetchone()
    return Window(*row) if row else None


def context_used(project: str, window_id: str) -> list[dict[str, Any]]:
    """Every distinct note and path read in the window, notes first, each with in_set and (outside) its reasons."""
    seen: dict[tuple[str, str], dict[str, Any]] = {}
    for r in reads(project, window_id):
        cur = seen.setdefault((r.kind, r.target), {"in_set": False, "reasons": []})
        cur["in_set"] = cur["in_set"] or r.in_set
        if r.reason and r.reason not in cur["reasons"]:
            cur["reasons"].append(r.reason)
    out = []
    for (kind, target), v in sorted(seen.items(), key=lambda kv: (0 if kv[0][0] == "note" else 1, kv[0][1])):
        item: dict[str, Any] = {"note": target} if kind == "note" else {"path": target}
        item["in_set"] = v["in_set"]
        if not v["in_set"]:
            item["reason"] = "; ".join(v["reasons"])
        out.append(item)
    return out


def read_code_paths(project: str, window_id: str) -> set[str]:
    """The code paths read in the window (a read of a directory covers every file under it)."""
    return {r.target for r in reads(project, window_id) if r.kind == "code"}


def covered(path: str, read: set[str]) -> bool:
    return path in read or any(t.endswith("/") and path.startswith(t) for t in read)


def outside_totals(project: str, window_id: str) -> list[tuple[str, int]]:
    """Outside reads in the window, per target, most characters first."""
    totals: dict[str, int] = {}
    for r in reads(project, window_id):
        if not r.in_set:
            totals[r.target] = totals.get(r.target, 0) + r.chars
    return sorted(totals.items(), key=lambda kv: (-kv[1], kv[0]))


def _budget(session: Session) -> int:
    from daedalus.sandbox.config import load_context_config

    return load_context_config(session.active_repo).exploration_budget


def soft_cap(session: Session) -> int:
    from daedalus.sandbox.config import load_context_config

    return load_context_config(session.active_repo).context_soft_cap


def budget_warning(session: Session, window_id: str) -> str | None:
    totals = outside_totals(session.active, window_id)
    total = sum(c for _, c in totals)
    budget = _budget(session)
    if total <= budget:
        return None
    most = ", ".join(f"{t} ({c:,} chars)" for t, c in totals[:5])
    return (f"Exploration budget passed: {total:,} characters read outside {session.active}'s context set in this "
            f"read window (the budget is {budget:,}). Read most: {most}. Ask Mohamed in chat whether to add those to "
            "the set, so the next session reads them in one call (he adds them with /context add or /context adopt). "
            "This read still went through; the budget only warns.")


REASON_NEEDED = ("an outside read needs a reason: {target} isn't in {project}'s active context set, so pass reason "
                 "(one line: why this task needs it, e.g. \"the spec's code: link points here\"). Nothing was read.")


class Reader:
    """daedalus-mcp's side of the soft boundary: one per server process, one read window per project."""

    def __init__(self, started_at: str | None = None) -> None:
        self.started_at = started_at or queue._now()
        self._windows: dict[str, str] = {}

    def window(self, project: str) -> str:
        """The project's current window: from the server starting, until read_context opens a new one."""
        if project not in self._windows:
            self._windows[project] = open_window(project, "server_start", self.started_at)
        return self._windows[project]

    def new_window(self, project: str) -> str:
        self._windows[project] = open_window(project, "read_context")
        return self._windows[project]

    def check(self, session: Session, kind: str, target: str, reason: str | None) -> bool:
        """In the set, or a non-empty reason: else refused before anything is read. Returns in_set."""
        inside = in_set(active(session.active).entries, kind, target)
        if not inside and (not isinstance(reason, str) or not reason.strip()):
            raise ContextError(REASON_NEEDED.format(target=target, project=session.active))
        return inside

    def record(self, session: Session, kind: str, target: str, tool: str, inside: bool, reason: str | None,
               chars: int) -> str | None:
        """Log the read; for an outside read past the budget, the warning its result starts with."""
        window = self.window(session.active)
        reason = " ".join(reason.split()) if isinstance(reason, str) and reason.strip() else None
        log_read(session.active, window, kind, target, tool, inside, reason, chars)
        return None if inside else budget_warning(session, window)

    def refuse(self, session: Session, kind: str, target: str, tool: str, reason: str | None, refusal: str) -> None:
        """Log a read refused for a missing reason, by rule 8, or by the path policy; then the caller re-raises."""
        reason = " ".join(reason.split()) if isinstance(reason, str) and reason.strip() else None
        inside = in_set(active(session.active).entries, kind, target)
        log_refused(session.active, self.window(session.active), kind, target, tool, inside, reason, refusal)

    def used(self, session: Session) -> list[dict[str, Any]]:
        return context_used(session.active, self.window(session.active))

    def refused(self, session: Session) -> list[dict[str, Any]]:
        return refused_reads(session.active, self.window(session.active))

    def read_paths(self, session: Session) -> set[str]:
        return read_code_paths(session.active, self.window(session.active))


# read_context -------------------------------------------------------------------------------------

def _header(kind: str, path: str, chars: int) -> str:
    return f"===== {kind} {path} ({chars:,} chars) ====="


def read_context(session: Session, reader: Reader) -> dict[str, Any]:
    """The active set's contents in one call, in the stable order, with a header per file. ★ Never cut: a file
    that would pass HARD_CAP is omitted whole and listed by name. Opens a new read window."""
    claude = model_facing(session)
    window = reader.new_window(session.active)
    current = active(session.active)
    found, skipped = items(claude, current.entries)
    used = 0
    parts: list[str] = []
    listed, omitted, unavailable = [], [], []
    returned: dict[Entry, list[Item]] = {}
    left_out: set[Entry] = set()
    for it in found:
        if it.text is None:
            unavailable.append({"kind": it.kind, "path": it.path, "why": it.problem})
            continue
        piece = _header(it.kind, it.path, len(it.text)) + "\n" + it.text
        if used + len(piece) > HARD_CAP:
            omitted.append({"kind": it.kind, "path": it.path, "chars": len(it.text)})
            left_out.add(it.entry)
            continue
        parts.append(piece)
        used += len(piece)
        listed.append({"kind": it.kind, "path": it.path, "chars": len(it.text)})
        returned.setdefault(it.entry, []).append(it)
    # ★ The log records what was returned. A directory whose every readable file came back is one read of the
    # directory, which counts for every file under it; one with a file omitted over the cap logs only the files
    # that came back.
    for entry, its in returned.items():
        if entry.is_dir and entry not in left_out:
            log_read(session.active, window, "code", entry.path, "read_context", True, None,
                     sum(len(i.text) for i in its))
        else:
            for i in its:
                log_read(session.active, window, i.kind, i.path, "read_context", True, None, len(i.text))
    out: dict[str, Any] = {"project": session.active, "window": window, "set": current.name,
                           "entries": listed, "total_chars": used}
    if not current.entries:
        out["note"] = (f"{session.active} has no active context set: Mohamed builds one with /context add. Until he "
                       "does, every read is outside the set and needs a reason.")
    else:
        out["note"] = ("These are the set's contents. Use the manifest and where_is before reading anything else; "
                       "every read outside the set needs a reason, and is logged where Mohamed can see it.")
    if omitted:
        out["omitted"] = omitted
        out["omitted_note"] = (f"Over the {HARD_CAP:,}-character cap, so omitted whole, never cut. They're in the set, "
                               "so read_note or read_code reads them with no reason needed.")
    if skipped:
        out["skipped"] = skipped
    if unavailable:
        out["unavailable"] = unavailable
    out["manifest"] = manifest(claude, current.entries)
    out["contents"] = "\n\n".join(parts)
    return out


def _context_files(session: Session) -> list[str]:
    found = [f"{session.active}:{rel}" for rel, _ in index.walk_markdown(session.active_vault)
             if rel.rsplit("/", 1)[-1] == "CONTEXT.md"]
    try:
        listed = tools.git(session.active_repo, "ls-files", "-z", "--cached").split("\0")
    except Exception:  # noqa: BLE001 - a hint list; a checkout git can't list has none
        listed = []
    found += [rel for rel in sorted(listed) if rel.rsplit("/", 1)[-1] == "CONTEXT.md" and not _under_vault(session, rel)]
    return sorted(found)


def manifest(session: Session, entries: Iterable[Entry]) -> dict[str, Any]:
    """Exploration hints, not contents: the in-set notes' wikilinks and code: links that point outside the set,
    and every CONTEXT.md in the vault and the code."""
    claude = model_facing(session)
    entries = list(entries)
    catalogs = tools._catalogs(claude)
    projects = [claude.active, *claude.pulled]
    links: list[dict[str, str]] = []
    code: list[dict[str, Any]] = []
    for e in sorted(entries, key=order):
        if e.kind != "note":
            continue
        vault, _, rel = e.path.partition(":")
        try:
            note, _ = notes.read_note(claude.vault_root(vault) / rel, claude, strict=False)
        except (PolicyError, OSError, KeyError, UnicodeDecodeError):
            continue
        for link in note.links:
            scope = [v for v in link_scope(link.key, vault, projects, SHARED_NAME) if v in catalogs]
            res = resolve(link.target, (catalogs[v] for v in scope))
            for m in res.matches:
                target = f"{m.vault}:{m.rel_path}"
                if m.rel_path in tools.ROOT_FILES or in_set(entries, "note", target):
                    continue
                item = {"from": e.path, "link": f"[[{link.target}]]", "note": target}
                if item not in links:
                    links.append(item)
        for p in note.frontmatter.get("code") or []:
            if not isinstance(p, str) or not p.strip():
                continue
            try:
                rel_p = _clean_rel(p)
            except ContextError:
                continue
            if in_set(entries, "code", rel_p) or in_set(entries, "code", rel_p.rstrip("/") + "/"):
                continue
            item = {"from": e.path, "code": rel_p,
                    "exists": os.path.lexists(session.active_repo / rel_p) and secret_match(rel_p) is None}
            if item not in code:
                code.append(item)
    return {"links": links, "code_links": code, "context_files": _context_files(claude),
            "allowed_commands": allowed_commands(session),
            "note": "Hints only, not contents. Reading any of these is a read outside the set: give a reason."}


def allowed_commands(session: Session) -> dict[str, Any]:
    """The programs the active project's daedalus.toml lets the sandbox run, exactly as the file lists them. ★ Read
    from the file, never pulled out of free text: commands written in a plan's task text must be on this list,
    because the sandbox refuses anything else."""
    from daedalus.sandbox.config import load_config
    from daedalus.sandbox.errors import SandboxConfigError

    try:
        allow = list(load_config(session.active_repo).allow)
        why = None
    except SandboxConfigError as e:
        allow, why = [], str(e).splitlines()[0]
    out: dict[str, Any] = {"programs": allow,
                           "note": ("Only these programs run, from the project's own venv, sandboxed. A command in a "
                                    "plan (done_when, a red_test_note, the body's verification steps) must start with "
                                    "one of them, or the sandbox refuses it.")}
    if why:
        out["problem"] = why
    return out


# where_is -----------------------------------------------------------------------------------------

_WORD = re.compile(r"\w+")
_PATHISH = re.compile(r"[A-Za-z0-9_./-]+")


def _words(text: str) -> list[str]:
    return [w.casefold() for w in _WORD.findall(text) if len(w) >= 2]


def _title(note) -> str:
    for line in note.body.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return ""


def _repo_files(session: Session) -> list[str]:
    return tools.list_files(model_facing(session)).files


def _coded_notes(session: Session) -> list[tuple[str, Any, list[str]]]:
    """(vault:rel, note, code paths) for every active-vault note with code: links. Code paths are relative to
    this project's checkout, so only the active vault's notes count."""
    claude = model_facing(session)
    out = []
    for rel, _ in sorted(index.walk_markdown(claude.active_vault)):
        if hidden(claude, rel):
            continue
        try:
            note, _ = notes.read_note(claude.active_vault / rel, claude, strict=False)
        except (PolicyError, OSError, UnicodeDecodeError):
            continue
        paths = [p.strip() for p in note.frontmatter.get("code") or [] if isinstance(p, str) and p.strip()]
        if paths:
            out.append((f"{claude.active}:{rel}", note, paths))
    return out


def _norm_code(p: str) -> str | None:
    try:
        return _clean_rel(p)
    except ContextError:
        return None


def where_is(session: Session, query: str) -> dict[str, Any]:
    """Where X is implemented, as ranked candidates with why each was found; no contents. Given a code path,
    the notes that point at it instead."""
    claude = model_facing(session)
    q = (query or "").strip()
    if not q:
        raise ContextError("where_is needs a query: a name, a feature, or a code path")
    files = _repo_files(claude)
    file_set = set(files)
    entries = active(claude.active).entries
    coded = _coded_notes(claude)
    target = _norm_code(q.strip("`"))
    if target is not None and (target in file_set or any(f.startswith(target.rstrip("/") + "/") for f in files)
                               or any(_norm_code(p) == target for _, _, ps in coded for p in ps)):
        hits = []
        for ref, note, paths in coded:
            for p in paths:
                n = _norm_code(p)
                if n is None:
                    continue
                if n == target or target.startswith(n.rstrip("/") + "/") or n.startswith(target.rstrip("/") + "/"):
                    hits.append({"note": ref, "title": _title(note), "code": p,
                                 "in_set": in_set(entries, "note", ref)})
        return {"mode": "reverse", "path": target, "notes": hits[:MAX_WHERE_IS],
                "truncated": len(hits) > MAX_WHERE_IS,
                "note": "Notes whose code: links point at this path (or a folder holding it). Read-only; no contents."}

    words = _words(q)
    if not words:
        raise ContextError(f"where_is found no words to look for in {query!r}")
    cands: dict[str, dict[str, Any]] = {}

    def add(path: str, kind: str, score: int, reason: str) -> None:
        c = cands.setdefault(path, {"path": path, "kind": kind, "score": 0, "reasons": []})
        if reason not in c["reasons"]:
            c["reasons"].append(reason)
            c["score"] += score

    hits = {(claude.active, h.rel_path) for h in index.open_index(claude.active_vault).search(q, 50, any_word=True)
            if not hidden(claude, h.rel_path)} if index.to_fts_query(q, any_word=True) else set()
    for ref, note, paths in coded:
        rel = ref.partition(":")[2]
        name_words = set(_words(rel.rsplit("/", 1)[-1].removesuffix(".md")) + _words(_title(note)))
        named = bool(name_words & set(words))
        found_by_search = (claude.active, rel) in hits
        for p in paths:
            n = _norm_code(p)
            if n is None or secret_match(n):
                continue
            if named:
                add(n, "code", 4, f"code: link in {ref}, whose name matches")
            elif found_by_search:
                add(n, "code", 2, f"code: link in {ref}, a note the search found (it links code)")
    for ctx in _context_files(claude):
        try:
            text = note_text(claude, ctx) if ":" in ctx else code_text(claude, ctx)
        except (PolicyError, OSError, ContextError, KeyError):
            continue
        for n, line in enumerate(text.splitlines(), 1):
            if not set(_words(line)) & set(words):
                continue
            tokens_ = {t.strip("./`'\"()[],:;") for t in _PATHISH.findall(line)}
            mentioned = [t for t in tokens_ if t and (t in file_set or any(f.startswith(t.rstrip("/") + "/")
                                                                           for f in files if "/" in t))]
            excerpt = line.strip()[:120]
            for t in sorted(mentioned):
                add(t, "code", 3, f"mentioned in {ctx} line {n}: {excerpt}")
            if not mentioned:
                add(ctx, "note" if ":" in ctx else "code", 1, f"{ctx} line {n} mentions it: {excerpt}")
    for f in files:
        low = f.casefold()
        matched = [w for w in words if len(w) >= 3 and w in low]
        if matched:
            add(f, "code", 1, f"the path matches {', '.join(repr(w) for w in matched)}")
    ranked = sorted(cands.values(), key=lambda c: (-c["score"], c["path"]))
    out = []
    for c in ranked[:MAX_WHERE_IS]:
        kind = c["kind"]
        out.append({"path": c["path"], "kind": kind,
                    "exists": c["path"] in file_set or kind == "note",
                    "in_set": in_set(entries, kind, c["path"]), "reasons": c["reasons"]})
    return {"mode": "find", "query": q, "candidates": out, "truncated": len(ranked) > MAX_WHERE_IS,
            "note": "Candidates only, best first, each with why it was found; no contents. Reading one that isn't in "
                    "the set is an outside read: give a reason."}


# Tab completion for /context add ------------------------------------------------------------------

def completions(session: Session) -> list[str]:
    """What /context add can complete to: active-vault note stems (when unique) and vault paths, other vaults'
    notes as vault:path, and the checkout's code files and folders (a folder with a trailing /)."""
    claude = model_facing(session)
    out: set[str] = set()
    catalogs = tools._catalogs(claude)
    stems: dict[str, int] = {}
    for cat in catalogs.values():
        for rel in cat.rels:
            stem = rel[:-3].rsplit("/", 1)[-1].casefold()
            stems[stem] = stems.get(stem, 0) + 1
    for vault, cat in catalogs.items():
        for rel in cat.rels:
            if rel in tools.ROOT_FILES:
                continue
            no_md = rel[:-3] if rel.casefold().endswith(".md") else rel
            if vault == claude.active:
                out.add(no_md)
                if stems.get(no_md.rsplit("/", 1)[-1].casefold()) == 1:
                    out.add(no_md.rsplit("/", 1)[-1])
            else:
                out.add(f"{vault}:{rel}")
    for f in _repo_files(claude):
        out.add(f)
        parts = f.split("/")
        for i in range(1, len(parts)):
            out.add("/".join(parts[:i]) + "/")
    return sorted(out)
