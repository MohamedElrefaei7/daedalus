"""The Context tab's prompt bar (commit 16b): "What should Claude see?"

Mohamed asks in plain language; DeepSeek, in the ``picker`` profile, looks with read tools only and answers with one
action, ``propose_context(changes)``. Every tool here is the picker's own (``Picker.specs``), served through the
agent's actor hook, so the chat and coder profiles never see them.

Read tools, all as a Claude-facing session, so the secrets deny list (rule 8) applies to every one:
``where_is``, ``search_notes`` (the FTS index), ``code_links`` (a note's ``code:`` paths), ``list_files(glob)``,
``search_code(pattern)`` (literal or regex over tracked files, ``path:line`` snippets, at most 200 hits), and
``read_head(path)`` (a file's first 4,000 characters).

``propose_context`` checks every change as ``/context add`` checks an entry (``context.check_changes``). Errors go
back to DeepSeek and nothing is recorded; a clean set of changes is recorded as a pick and ends the turn. Applying it
is the command layer's: the server runs ``/context pick <id>`` through the registry, which applies it at once or,
past the soft cap, waits for Apply anyway; ``/context undo <id>`` puts the set back exactly.
"""

from __future__ import annotations

import fnmatch
import json
import re
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from daedalus import toolset
from daedalus.core import activity, context, tools
from daedalus.core.policy import Op, PolicyError, authorize, secret_match
from daedalus.core.session import Area, Session
from daedalus.terminal import prompts
from daedalus.terminal.agent import ToolOutcome, cap_result

from . import panels

if TYPE_CHECKING:
    from .state import App

PROPOSED = "proposed"
MAX_HITS = 200
MAX_FILES = 500
HEAD_CHARS = 4_000
SNIPPET = 200
MAX_SEARCH_BYTES = 1_000_000  # a tracked file bigger than this isn't searched (it's named as skipped)
BINARY_SNIFF = 8192


def _obj(props: dict[str, Any], required: tuple[str, ...]) -> dict[str, Any]:
    return {"type": "object", "properties": props, "required": list(required), "additionalProperties": False}


_S = {"type": "string"}
SPECS: dict[str, tuple[str, dict[str, Any]]] = {
    "where_is": ("Read-only. Where something lives: notes whose code: links name it, and files and notes whose path "
                 "or title matches. Start here.", _obj({"query": _S}, ("query",))),
    "search_notes": ("Read-only. Full-text lookup over the notes in scope, best match first: vault:path, title, "
                     "snippet.", _obj({"query": _S}, ("query",))),
    "code_links": ("Read-only. A note's code: paths (the code it's about). note is a stem or vault:path.",
                   _obj({"note": _S}, ("note",))),
    "list_files": (f"Read-only. Files in the checkout matching a glob (e.g. 'src/**/*.py', 'tests/*'), at most "
                   f"{MAX_FILES}. Secrets files are left out.", _obj({"glob": _S}, ("glob",))),
    "search_code": (f"Read-only. Search the tracked files for a literal string, or a regex with regex: true. Returns "
                    f"path:line: snippet, at most {MAX_HITS} hits. Secrets files are never searched.",
                    _obj({"pattern": _S, "regex": {"type": "boolean"}}, ("pattern",))),
    "read_head": (f"Read-only. The first {HEAD_CHARS:,} characters of a file in the checkout. Secrets files are "
                  "refused.", _obj({"path": _S}, ("path",))),
    "propose_context": (
        "Your answer: the changes to Claude's context set. changes is a list of {op: 'add' or 'remove', entry, "
        "reason}: entry is a note (a stem or vault:path) or a code path (a file, or a folder ending in /); reason is "
        "one line saying why Claude should (or needn't) see it, shown to Mohamed on hover. Every entry is checked as "
        "Mohamed's own add would be; errors come back to you to fix. Call it once, last.",
        _obj({"changes": {"type": "array", "items": _obj({"op": {"type": "string", "enum": ["add", "remove"]},
                                                          "entry": _S, "reason": _S}, ("op", "entry", "reason"))}},
             ("changes",))),
}


def _claude(session: Session) -> Session:
    return session if session.deny_secrets else replace(session, deny_secrets=True)


def _repo_files(session: Session, tracked_only: bool = False) -> list[str]:
    files = panels.checkout_files(session)
    return sorted(p for p, tracked in files.items() if (tracked or not tracked_only) and secret_match(p) is None)


@activity.recorded("find_files", lambda s, glob: ("folder", ".", glob))
def list_files(session: Session, glob: str) -> dict[str, Any]:
    glob = glob.strip().lstrip("./") or "*"
    pat = glob if "/" in glob or glob.startswith("**") else f"**/{glob}"
    found = [p for p in _repo_files(session) if fnmatch.fnmatchcase(p, pat) or fnmatch.fnmatchcase(p, glob)]
    return {"files": found[:MAX_FILES], "truncated": len(found) > MAX_FILES}


@activity.recorded("search_code", lambda s, pattern, regex=False: ("folder", ".", pattern))
def search_code(session: Session, pattern: str, regex: bool = False) -> dict[str, Any]:
    """★ Tracked files only, never one on the secrets deny list (left out of the list itself), never under vault/."""
    if not pattern:
        raise ValueError("pattern is empty")
    try:
        rx = re.compile(pattern if regex else re.escape(pattern))
    except re.error as e:
        raise ValueError(f"pattern isn't a valid regex ({e}); pass regex: false to search for it literally") from None
    hits: list[str] = []
    skipped: list[str] = []
    more = False
    root = session.active_repo
    for rel in _repo_files(session, tracked_only=True):
        path = root / rel
        try:
            if path.is_symlink() or not path.is_file():
                continue
            if path.stat().st_size > MAX_SEARCH_BYTES:
                skipped.append(f"{rel} (over {MAX_SEARCH_BYTES:,} bytes)")
                continue
            data = path.read_bytes()
        except OSError:
            continue
        if b"\0" in data[:BINARY_SNIFF]:
            continue
        for n, line in enumerate(data.decode("utf-8", "replace").splitlines(), 1):
            if rx.search(line):
                if len(hits) >= MAX_HITS:
                    more = True
                    break
                hits.append(f"{rel}:{n}: {line.strip()[:SNIPPET]}")
        if more:
            break
    out: dict[str, Any] = {"hits": hits, "truncated": more}
    if skipped:
        out["skipped"] = skipped[:20]
    return out


@activity.recorded("read_head", lambda s, rel: ("file", rel))
def read_head(session: Session, rel: str) -> dict[str, Any]:
    claude = _claude(session)
    clean = context._clean_rel(rel)
    if context._under_vault(session, clean):
        raise ValueError(f"{rel} is a vault note: use search_notes or code_links, and add it by its stem")
    auth = authorize(session.active_repo / clean, Op.READ, claude)  # ★ rule 8 refuses a secrets file here
    if auth.area is not Area.ACTIVE_REPO or not auth.path.is_file():
        raise ValueError(f"{rel} isn't a file in {session.active}'s checkout")
    data = auth.path.read_bytes()
    if b"\0" in data[:BINARY_SNIFF]:
        raise ValueError(f"{rel} is binary")
    text = data.decode("utf-8", "replace")
    return {"path": auth.rel, "chars": len(text), "head": text[:HEAD_CHARS], "cut": len(text) > HEAD_CHARS}


@activity.recorded("code_links", lambda s, note: ("note", note))
def code_links(session: Session, note: str) -> dict[str, Any]:
    entry = context.resolve_entry(session, note).entry
    if entry.kind != "note":
        raise ValueError(f"{note} is code, not a note")
    return {"note": entry.path, "code": context.note_code_paths(session, entry.path)}


PREAMBLE = prompts.PICKER_PREAMBLE


class Picker:
    """One request's tools and its one action, for the picker profile (``terminal.agent.Actor``)."""

    def __init__(self, app: "App", request: str) -> None:
        self.app = app
        self.request = request
        self.pick: context.Pick | None = None
        # ★ Files he or DeepSeek asked for that Claude may not read (commit 21b): he's told, by the server.
        self.kept_out: dict[str, None] = dict.fromkeys(self._asked_for_secrets())

    @property
    def session(self) -> Session:
        return _claude(self.app.session)

    def _asked_for_secrets(self) -> list[str]:
        words = [w for raw in self.request.split() if secret_match(w := raw.strip("\"'`“”‘’,;:!?()[]").removesuffix("."))]
        if not words:
            return []
        repo = self.app.session.active_repo
        names = {p.rpartition("/")[2] for p in panels.checkout_files(self.app.session)}
        return [w for w in words if not w.startswith(("/", "~")) and ".." not in w.split("/")
                and (w in names or (repo / w).is_file())]

    def specs(self) -> list[dict[str, Any]]:
        return [{"type": "function", "function": {"name": n, "description": d, "parameters": p}}
                for n, (d, p) in SPECS.items()]

    def names(self) -> tuple[str, ...]:
        return tuple(SPECS)

    def message(self) -> str:
        """The user message: what Mohamed asked, and the set as it is, with the soft cap."""
        s = self.app.session
        current = context.active(s.active).entries
        sizes, _ = context.sizes(s, current) if current else ([], [])
        why = context.reasons(s.active)
        total = sum(z.chars for z in sizes)
        lines = [f"- {z.entry.kind} {z.entry.path} (≈{context.tokens(z.chars):,} tokens)"
                 + (f": {why[z.entry]}" if z.entry in why else "") for z in sizes]
        return (f"Mohamed asks: {self.request}\n\n{s.active}'s context set now: {len(current)} entries, "
                f"≈{context.tokens(total):,} tokens; the soft cap is ≈{context.tokens(context.soft_cap(s)):,} tokens."
                + ("\n" + "\n".join(lines) if lines else ""))

    def run(self, name: str, raw_args: str) -> ToolOutcome:
        try:
            args = json.loads(raw_args or "{}")
            if not isinstance(args, dict):
                raise ValueError("arguments must be a JSON object")
        except ValueError as e:
            return ToolOutcome(name, {}, False, f"Arguments for {name} aren't valid JSON ({e}); send a JSON object.")
        spec = SPECS.get(name)
        if spec is None:
            return ToolOutcome(name, args, False, f"Unknown tool {name!r}. Tools: {', '.join(SPECS)}.")
        props, required = spec[1]["properties"], spec[1]["required"]
        extra, missing = sorted(set(args) - set(props)), [k for k in required if k not in args]
        if extra or missing:
            return ToolOutcome(name, args, False, f"{name}: unknown {extra}, missing {missing}.")
        if name == "propose_context":
            return self._propose(args)
        try:
            s = self.session
            if name == "where_is":
                result = context.where_is(s, str(args["query"]))
            elif name == "search_notes":
                result = toolset.search(s, str(args["query"]))
            elif name == "code_links":
                result = code_links(s, str(args["note"]))
            elif name == "list_files":
                result = list_files(s, str(args["glob"]))
            elif name == "search_code":
                result = search_code(s, str(args["pattern"]), bool(args.get("regex", False)))
            else:
                result = read_head(s, str(args["path"]))
        except PolicyError as e:
            if e.rule == 8:
                self.kept_out[str(args.get("path") or args.get("note"))] = None
            return ToolOutcome(name, args, False, f"refused by rule {e.rule}: {e.reason}")
        except (context.ContextError, tools.RefError, ValueError, OSError) as e:
            return ToolOutcome(name, args, False, str(e))
        return ToolOutcome(name, args, True, cap_result(json.dumps(result, ensure_ascii=False)), result=result)

    def _propose(self, args: dict[str, Any]) -> ToolOutcome:
        with activity.action(self.app.session, "propose_context") as span:
            out = self._record(args)
            span.outcome = "ok" if out.ok else "refused"
            return out

    def _record(self, args: dict[str, Any]) -> ToolOutcome:
        if self.pick is not None:
            return ToolOutcome("propose_context", args, False, "You already proposed this request's changes.")
        for c in args["changes"] if isinstance(args.get("changes"), list) else ():
            if isinstance(c, dict) and c.get("op") == "add" and isinstance(c.get("entry"), str) and secret_match(c["entry"]):
                self.kept_out[c["entry"]] = None
        changes, errors = context.check_changes(self.app.session, args.get("changes"))
        if errors:
            return ToolOutcome("propose_context", args, False,
                               "Nothing was proposed. Fix these and call propose_context again:\n- "
                               + "\n- ".join(errors))
        self.pick = context.propose_pick(self.app.session, self.request, "", changes)
        result = {"status": PROPOSED, "pick": self.pick.id, "changes": len(changes)}
        return ToolOutcome("propose_context", args, True, json.dumps(result), result=result)
