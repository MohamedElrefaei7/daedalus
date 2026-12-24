"""What the workspace shows (commit 17b): the graph's files and links, the agents' cards, and their windows.

Read-only. Every sentence comes from ``describe`` and every position from ``layout``; the page only draws.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from daedalus.core import activity, index, lint, planruns, queue
from daedalus.core.policy import secret_match
from daedalus.core.registry import SHARED_NAME
from daedalus.core.session import Session

from . import describe, layout, panels

COLLAPSE_AT = 400  # a folder with more files is one shape with a count
CLAUDE_MINUTES = 10  # Claude is here while its last read is this recent
ORCHESTRATOR = "orchestrator"


# The graph ------------------------------------------------------------------------------------------

def folder_of(file: str) -> str:
    """``alpha:decisions/x.md`` → ``alpha:decisions/``; ``src/a.py`` → ``src/``; a root file → ``alpha:`` or ``./``."""
    vault, colon, rel = file.rpartition(":")
    folder = rel.rpartition("/")[0]
    if colon:
        return f"{vault}:{folder}/" if folder else f"{vault}:"
    return f"{folder}/" if folder else "./"


def _folder_name(folder: str, project: str) -> str:
    vault, colon, rel = folder.rpartition(":")
    rel = rel.strip("/")
    if not colon:
        return project if rel == "." else rel
    if vault == project:
        return rel or "vault"
    return f"{vault}/{rel}" if rel else vault


def _secret(file: str) -> bool:
    return secret_match(file.rpartition(":")[2]) is not None


def files(session: Session) -> set[str]:
    """★ What the graph draws, by the panels' own listing rules: the project's and the shared vault's notes, the
    checkout's tracked files, and what agents touched lately that isn't on main yet. Never a secrets-list file."""
    out = {rel for rel, tracked in panels.checkout_files(session).items() if tracked}
    for vault in (session.active, SHARED_NAME):
        out |= {f"{vault}:{rel}" for rel, _ in index.walk_markdown(session.vault_root(vault))}
    for e in activity.snapshot(session.active)["events"]:
        if e["target_kind"] == "file" or (e["target_kind"] == "note" and ":" in (e["target"] or "")
                                          and e["target"].endswith(".md")):
            if e["target"] and not e["target"].startswith("("):
                out.add(e["target"])
    return {f for f in out if not _secret(f)}


def _links(session: Session, known: set[str], folders: dict[str, list[str]]) -> list[list[str]]:
    """Wikilinks between notes and ``code:`` paths, each pair once; an end in a collapsed folder is the folder."""
    ctx = lint.context(session.registry, [session.active])

    def end(node: str) -> str:
        folder = folder_of(node)
        return folder if len(folders[folder]) > COLLAPSE_AT else node

    pairs: set[tuple[str, str]] = set()
    for doc, _target, _line, _key, res in lint._links(ctx):
        a = f"{doc.vault}:{doc.rel}"
        for m in res.matches if len(res.matches) == 1 else ():
            b = f"{m.vault}:{m.rel_path}"
            if a in known and b in known:
                pairs.add(tuple(sorted((end(a), end(b)))))  # type: ignore[arg-type]
    for doc, _vault, _raw, parts in lint._code_links(ctx):
        a, path = f"{doc.vault}:{doc.rel}", "/".join(parts)
        b = end(path) if path in known else f"{path}/" if f"{path}/" in folders else None
        if a in known and b is not None:
            pairs.add(tuple(sorted((end(a), b))))  # type: ignore[arg-type]
    return [list(p) for p in sorted(pairs) if p[0] != p[1]]


def graph(session: Session) -> dict[str, Any]:
    known = files(session)
    folders: dict[str, list[str]] = {}
    for f in sorted(known):
        folders.setdefault(folder_of(f), []).append(f)
    at = layout.place(folders, list(describe.AGENTS))
    out = []
    for folder in sorted(folders):
        collapsed = len(folders[folder]) > COLLAPSE_AT
        name = _folder_name(folder, session.active)
        out.append({"id": folder, "at": at["folders"][folder], "collapsed": collapsed,
                    "name": describe.folder_label(name, len(folders[folder]), collapsed),
                    "files": [{"id": f, "name": f.rpartition(":")[2].rpartition("/")[2].removesuffix(".md"),
                               "note": ":" in f, "off": at["files"][f]} for f in folders[folder]]})
    return {"project": session.active, "folders": out, "links": _links(session, known, folders),
            "agents": at["agents"], "you": at["you"]}


# The agents -----------------------------------------------------------------------------------------

def _coder_state(session: Session, waiting: bool, working: bool) -> tuple[str, str]:
    run = planruns.latest(session.active)
    if waiting:
        return "Waiting for you", "warn"
    if run is not None and run.status == "running":
        from daedalus.terminal import planrun

        for t in planruns.tasks(run.id):
            if t.status == "running":
                try:
                    limits = {str(f.get("id")): f.get("max_iterations")
                              for f in planrun._task_fields(session, queue.get(run.plan_change_id))}
                except (queue.ProposalError, OSError, ValueError):
                    limits = {}
                of = limits.get(t.task_id)
                n = t.iterations + 1
                return describe.try_count(t.task_id, min(n, of) if of else n, of), "good"
        return "Working", "good"
    if working:
        return "Working", "good"
    if run is not None and run.status in ("stopped", "failed") and not run.closed:
        return describe.stopped_run(f"{run.slug} v{run.version}", run.stop_reason), "warn"
    return "Idle", "dim"


def agents(session: Session, *, cards: int = 0, confirm: str | None = None, lint_text: str = "") -> dict[str, Any]:
    """Who is here, and what each is doing. ``cards``: action cards nobody has answered. ``confirm``: the panel of an
    open question (``""`` for a plain one), or None. ★ The coder at a check-in is waiting, not working."""
    project = session.active
    spans = activity.open_spans(project)
    coder_waits = confirm in ("checkin", "satisfied", "guidance")
    waiting = cards + (confirm is not None)
    here = [ORCHESTRATOR, "coder"]
    seen = activity.last_read(project, "claude")
    now = datetime.now(timezone.utc)
    age = (now - datetime.fromisoformat(seen.replace("Z", "+00:00"))) if seen else None
    if age is not None and age <= timedelta(minutes=CLAUDE_MINUTES):
        here.append("claude")
    out = []
    for slug in here:
        name, specialty = describe.AGENTS[slug]
        mine = [e for e in spans if e["agent"] == slug]
        working = bool(mine) and not (slug == "coder" and coder_waits)
        acts = [e for e in mine if e["kind"] != "say"] or mine
        if slug == ORCHESTRATOR:
            state, tone = describe.waiting_for_you(waiting), "warn" if waiting else "good" if working else "dim"
        elif slug == "coder":
            state, tone = _coder_state(session, coder_waits, working)
        else:
            state, tone = describe.ago(age.total_seconds() if age else 0), "good" if working else "dim"
        out.append({"slug": slug, "name": name, "specialty": specialty, "working": working,
                    # ★ Waiting on Mohamed: its arrow points at him, and it isn't idle.
                    "asking": cards > 0 and not working if slug == ORCHESTRATOR else slug == "coder" and coder_waits,
                    "doing": acts[-1]["label"] if working else describe.NOTHING, "state": state, "tone": tone,
                    "lint": "" if slug == ORCHESTRATOR else lint_text, "about": describe.about(slug)})
    return {"project": project, "agents": out, "waiting": waiting, "waiting_text": describe.waiting_for_you(waiting),
            "count": describe.chipping(sum(a["working"] for a in out), len(out))}


# The windows ----------------------------------------------------------------------------------------

def transcript(session: Session, agent: str, event: int = 0, row: int = 0) -> dict[str, Any]:
    """An agent's actions in their real order, whole: the latest ones, or those with anything new since a cursor.
    ★ From the feed's file, not from what the graph had time to show."""
    got = activity.transcript(session.active, agent, event, row)
    return {"project": session.active, "agent": agent, "event": got["event"], "row": got["row"],
            "earlier": describe.earlier(got["earlier"]),
            "entries": [describe.transcript_entry(*t) for t in got["actions"]]}
