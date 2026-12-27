"""Looking through the project before deciding what Claude needs: read tools only (commits 16b and 23e), for a DeepSeek turn whose tools are
its actor's.

Every one reads as a Claude-facing session, so the secrets deny list (rule 8) applies to all of them: ``where_is``, ``search_notes`` (the
FTS index), ``code_links`` (a note's ``code:`` paths), ``list_files(glob)``, ``search_code(pattern)`` (literal or regex over tracked files,
``path:line`` snippets, at most 200 hits), and ``read_head(path)`` (a file's first 4,000 characters)."""

from __future__ import annotations

import fnmatch
import re
from dataclasses import replace
from typing import Any

from daedalus import toolset
from daedalus.core import activity, context
from daedalus.core.policy import Op, authorize, secret_match
from daedalus.core.session import Area, Session

from . import panels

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


def run(session: Session, name: str, args: dict[str, Any]) -> dict[str, Any]:
    """One of ``SPECS``, already checked for its arguments."""
    s = _claude(session)
    if name == "where_is":
        return context.where_is(s, str(args["query"]))
    if name == "search_notes":
        return toolset.search(s, str(args["query"]))
    if name == "code_links":
        return code_links(s, str(args["note"]))
    if name == "list_files":
        return list_files(s, str(args["glob"]))
    if name == "search_code":
        return search_code(s, str(args["pattern"]), bool(args.get("regex", False)))
    return read_head(s, str(args["path"]))
