"""What Claude reads in its own app, through daedalus-mcp (commit 13), and finding where something is.

★ Mohamed doesn't choose what Claude sees (commit 23f). The orchestrator's briefing for what he asked for is what Claude is
given (``planning.held``), and reading past it is a soft boundary: daedalus-mcp (the Reader below) requires a stated reason for
every other read, logs every read (context_reads), and warns once those pass the exploration budget in a read window. The server,
not Claude, records what was read, so a plan's context_used, and the rule that a plan can't change a file nobody read, rest on
that log.

A read window runs from the latest read_context call, or from the server
starting, whichever is later, per project. One daedalus-mcp process can serve
several Claude conversations, so a window can mix reads from more than one of
them; that isn't solved here.

The sets Mohamed once chose by hand are still in the queue database (context_active, context_sets, context_reasons,
context_picks). Nothing reads or writes them.
"""

from __future__ import annotations

import os
import re
from contextlib import closing
from dataclasses import dataclass, replace
from typing import Any, Collection

from . import activity, checks, index, notes, planning, queue, roles, schema, tools
from .links import link_scope, resolve
from .policy import Op, PolicyError, authorize, hidden, secret_match
from .registry import SHARED_NAME
from .session import Area, Session

MAX_WHERE_IS = 30
BINARY_SNIFF = 8192


class ContextError(ValueError):
    """A name, or a read, that's refused; the message says why and what to do."""


def _claude(session: Session) -> Session:
    """What's here is for Claude, so every check runs as a Claude-facing session: rule 8 (secrets) applies."""
    return session if session.deny_secrets else replace(session, deny_secrets=True)


def _refused(e: PolicyError) -> str:
    return f"refused by rule {e.rule}: {e.reason}"


# Names, checked -----------------------------------------------------------------------------------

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


# Git is asked for the tracked files once per state of its index (commit 22d).

_tracked: dict[str, tuple[tuple[int, ...], tuple[str, ...]]] = {}
_index_of: dict[str, str] = {}


def tracked(repo: Any) -> tuple[str, ...]:
    """Every tracked path in the checkout, sorted. Git replaces its index file whole, so its stamp says when to ask again."""
    key = str(repo)
    if key not in _index_of:
        _index_of[key] = os.path.join(key, tools.git(repo, "rev-parse", "--git-path", "index").strip())
    try:
        st = os.stat(_index_of[key])
        stamp = (st.st_ino, st.st_mtime_ns, st.st_ctime_ns, st.st_size)
    except OSError:
        stamp = ()
    had = _tracked.get(key)
    if had is None or not stamp or had[0] != stamp:
        found = tools.git(repo, "ls-files", "-z", "--cached")
        had = _tracked[key] = (stamp, tuple(sorted({p for p in found.split("\0") if p})))
    return had[1]


def note_of(session: Session, raw: str) -> str:
    """The note ``raw`` names (a stem, a vault path or a link), as ``vault:rel_path``, checked: it's one note, it exists, and
    Claude may read it."""
    if not (raw := (raw or "").strip()):
        raise ContextError("an empty name names nothing")
    claude = _claude(session)
    try:
        m = tools.resolve_ref(claude, raw)  # one that could be two is refused, as with links
        auth = authorize(session.vault_root(m.vault) / m.rel_path, Op.READ, claude)
    except PolicyError as e:
        raise ContextError(f"{raw!r}: {_refused(e)}") from None
    except tools.RefError as e:
        raise ContextError(str(e)) from None
    if not auth.rel.casefold().endswith(".md") or not auth.path.is_file():
        raise ContextError(f"{raw!r}: {m.vault}:{m.rel_path} isn't a note in the vault")
    return f"{auth.vault}:{auth.rel}"


def note_code_paths(session: Session, note_path: str) -> list[str]:
    vault, _, rel = note_path.partition(":")
    text = authorize(session.vault_root(vault) / rel, Op.READ, _claude(session)).path.read_text("utf-8")
    return tools.code_links(text)


# Contents --------------------------------------------------------------------------------------

def note_text(session: Session, note_path: str) -> str:
    vault, _, rel = note_path.partition(":")
    return authorize(session.vault_root(vault) / rel, Op.READ, _claude(session)).path.read_text("utf-8")


def code_text(session: Session, rel: str) -> str:
    auth = authorize(session.active_repo / rel, Op.READ, _claude(session))
    if auth.area is not Area.ACTIVE_REPO:
        raise ContextError(f"{rel} isn't code in the checkout")
    data = auth.path.read_bytes()
    if b"\0" in data[:BINARY_SNIFF]:
        raise ContextError(f"{rel} looks binary, so it isn't returned")
    return data.decode("utf-8", errors="replace")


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
    """The window with the latest read (or refused read) in it, else the latest opened: what Claude's window shows."""
    with closing(queue.connect()) as con:
        row = con.execute(
            "SELECT w.id, w.project, w.opened_by, w.opened_at, w.pid FROM context_windows w "
            "LEFT JOIN context_reads r ON r.window_id = w.id AND r.project = w.project WHERE w.project = ? "
            "GROUP BY w.id ORDER BY MAX(COALESCE(r.read_at, w.opened_at), w.opened_at) DESC, w.rowid DESC LIMIT 1",
            (project,)).fetchone()
    return Window(*row) if row else None


def context_used(project: str, window_id: str) -> list[dict[str, Any]]:
    """Every distinct note and path read in the window, notes first, each with why it was read, and ``in_set``: the briefing gave
    it."""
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
        if v["reasons"] or not v["in_set"]:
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


def budget_warning(session: Session, window_id: str) -> str | None:
    totals = outside_totals(session.active, window_id)
    total = sum(c for _, c in totals)
    budget = _budget(session)
    if total <= budget:
        return None
    most = ", ".join(f"{t} ({c:,} chars)" for t, c in totals[:5])
    return (f"Exploration budget passed: {total:,} characters read that the briefing for {session.active} didn't give, in this read "
            f"window (the budget is {budget:,}). Read most: {most}. Tell Mohamed in chat what you still need and why before you read much "
            "more. This read still went through; the budget only warns.")


REASON_NEEDED = ("this read needs a reason: {target} isn't in the briefing for {project}, so pass reason "
                 "(one line: why this task needs it, e.g. \"the spec's code: link points here\"). Nothing was read.")


def given(project: str) -> dict[tuple[str, str], str]:
    """★ What the orchestrator's latest briefing gave Claude, each with its reason: (note or code, its path)."""
    p = planning.briefed(project)
    return {(h.kind, h.target): h.reason for h in planning.held(p.id) if h.given} if p else {}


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
        """In the briefing, or a non-empty reason: else refused before anything is read. True if it's in the briefing."""
        inside = (kind, target) in given(session.active)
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
        inside = (kind, target) in given(session.active)
        log_refused(session.active, self.window(session.active), kind, target, tool, inside, reason, refusal)

    def used(self, session: Session) -> list[dict[str, Any]]:
        return context_used(session.active, self.window(session.active))

    def refused(self, session: Session) -> list[dict[str, Any]]:
        return refused_reads(session.active, self.window(session.active))

    def read_paths(self, session: Session) -> set[str]:
        return read_code_paths(session.active, self.window(session.active))


# What there is besides ------------------------------------------------------------------------------

def _context_files(session: Session) -> list[str]:
    found = [f"{session.active}:{rel}" for rel, _ in index.walk_markdown(session.active_vault)
             if rel.rsplit("/", 1)[-1] == "CONTEXT.md"]
    try:
        listed = tools.git(session.active_repo, "ls-files", "-z", "--cached").split("\0")
    except Exception:  # noqa: BLE001 - a hint list; a checkout git can't list has none
        listed = []
    found += [rel for rel in sorted(listed) if rel.rsplit("/", 1)[-1] == "CONTEXT.md" and not _under_vault(session, rel)]
    return sorted(found)


def manifest(session: Session, had: Collection[tuple[str, str]]) -> dict[str, Any]:
    """Hints, not contents: the links and code: links that point outside what Claude ``had``, and every CONTEXT.md in the
    vault and the code."""
    claude = _claude(session)
    catalogs = tools._catalogs(claude)
    projects = [claude.active, *claude.pulled]
    links: list[dict[str, str]] = []
    code: list[dict[str, Any]] = []
    for path in sorted(p for kind, p in had if kind == "note"):
        vault, _, rel = path.partition(":")
        try:
            note, _ = notes.read_note(claude.vault_root(vault) / rel, claude, strict=False)
        except (PolicyError, OSError, KeyError, UnicodeDecodeError):
            continue
        for link in note.links:
            scope = [v for v in link_scope(link.key, vault, projects, SHARED_NAME) if v in catalogs]
            res = resolve(link.target, (catalogs[v] for v in scope))
            for m in res.matches:
                target = f"{m.vault}:{m.rel_path}"
                if m.rel_path in schema.ROOT_FILES or ("note", target) in had:
                    continue
                item = {"from": path, "link": f"[[{link.target}]]", "note": target}
                if item not in links:
                    links.append(item)
        for p in note.frontmatter.get("code") or []:
            if not isinstance(p, str) or not p.strip():
                continue
            try:
                rel_p = _clean_rel(p)
            except ContextError:
                continue
            if ("code", rel_p) in had:
                continue
            item = {"from": path, "code": rel_p,
                    "exists": os.path.lexists(session.active_repo / rel_p) and secret_match(rel_p) is None}
            if item not in code:
                code.append(item)
    return {"links": links, "code_links": code, "context_files": _context_files(claude),
            "allowed_commands": allowed_commands(session), "agents": roles.summary(session), **questions_waiting(session),
            "note": "Hints only, not contents. Reading any of these needs a reason."}


def questions_waiting(session: Session) -> dict[str, Any]:
    """What Mohamed or the orchestrator saved for Claude (commit 19c), if anything."""
    from . import items

    n, asked = items.unanswered_by_claude(session.active), len(planning.waiting(session.active))
    return {**({"questions_waiting": f"{n} saved for you: read open_questions, and suggest_answer to each"} if n else {}),
            **({"plans_wanted": f"Mohamed asked for {asked} in Daedalus: list_plans has it in his own words"} if asked else {})}


def allowed_commands(session: Session) -> dict[str, Any]:
    """The programs the active project's daedalus.toml lets the sandbox run, exactly as the file lists them. ★ Read
    from the file, never pulled out of free text: commands written in a plan's task text must be on this list,
    because the sandbox refuses anything else."""
    from daedalus.sandbox.config import load_config
    from daedalus.sandbox.errors import SandboxConfigError

    try:
        config = load_config(session.active_repo)
        allow, lint, why = list(config.allow), " and ".join(" ".join(c.argv) for c in config.linters), None
        tests = [{"name": c.name, "run": " ".join(c.argv), "covers": list(c.covers)} for c in config.more if c.kind == checks.TEST]
    except SandboxConfigError as e:
        allow, lint, why, tests = [], "", str(e).splitlines()[0], []
    out: dict[str, Any] = {"programs": allow,
                           "note": ("Only these programs run, from the project's own venv, sandboxed. A command in a "
                                    "plan (done_when, a red_test_note, the body's verification steps) must start with "
                                    "one of them, or the sandbox refuses it.")}
    if lint:
        out["lint"] = lint
    if tests:
        out["test_checks"] = tests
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
    return tools.list_files(_claude(session)).files


def _coded_notes(session: Session) -> list[tuple[str, Any, list[str]]]:
    """(vault:rel, note, code paths) for every active-vault note with code: links. Code paths are relative to
    this project's checkout, so only the active vault's notes count."""
    claude = _claude(session)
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


@activity.recorded("where_is", lambda s, query: ("folder", ".", query))
def where_is(session: Session, query: str) -> dict[str, Any]:
    """Where X is implemented, as ranked candidates with why each was found; no contents. Given a code path,
    the notes that point at it instead."""
    claude = _claude(session)
    q = (query or "").strip()
    if not q:
        raise ContextError("where_is needs a query: a name, a feature, or a code path")
    files = _repo_files(claude)
    file_set = set(files)
    had = given(claude.active)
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
                                 "in_briefing": ("note", ref) in had})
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
                    "in_briefing": (kind, c["path"]) in had, "reasons": c["reasons"]})
    return {"mode": "find", "query": q, "candidates": out, "truncated": len(ranked) > MAX_WHERE_IS,
            "note": "Candidates only, best first, each with why it was found; no contents. Reading one that isn't in "
                    "the briefing needs a reason."}
