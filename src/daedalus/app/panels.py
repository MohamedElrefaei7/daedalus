"""What the browser's panels show (commit 14b): the context tree and set, Claude's reads, the plans and a plan in
detail, and a note for the drawer. Read-only: every change a panel makes is a slash command, dispatched through the
one registry (``commands.REGISTRY``), so the panels add no new way to change anything.

The REPL's ``/context``, ``/context log`` and the plans' version diff use the same functions, so both front ends
show the same numbers.
"""

from __future__ import annotations

import difflib
import os
from dataclasses import replace
from typing import Any

import yaml

from daedalus.core import context, index, notes, plans, planruns, queue, tools
from daedalus.core.policy import Op, PolicyError, authorize, secret_match
from daedalus.core.registry import SHARED_NAME
from daedalus.core.session import Session

from . import describe

ROOTS = ("vault", "code", "shared")
SHARED_WHY = "the shared vault is always in scope: a context set holds the project's own notes and code"


class PanelError(ValueError):
    """A panel asked for something that isn't there or can't be shown; the message says which."""


def _claude(session: Session) -> Session:
    return session if session.deny_secrets else replace(session, deny_secrets=True)


def _secret_why(rel: str) -> str | None:
    hit = secret_match(rel)
    if hit is None:
        return None
    return f"'{hit[0]}' matches the secrets deny list ({hit[1]}): Claude can't read it, so it can't be in a set"


# The tree ----------------------------------------------------------------------------------------------

def checkout_files(session: Session) -> dict[str, bool]:
    """Every file in the checkout a tree may show, mapped to whether git tracks it: tracked files plus untracked
    ones that aren't ignored. Never .git, .obsidian, or the checkout's vault/."""
    repo = session.active_repo
    tracked = {p for p in tools.git(repo, "ls-files", "-z", "--cached").split("\0") if p}
    others = {p for p in tools.git(repo, "ls-files", "-z", "--others", "--exclude-standard").split("\0") if p}
    out: dict[str, bool] = {}
    for rel in tracked | others:
        parts = rel.split("/")
        if any(s.casefold() in (".git", ".obsidian") for s in parts) or context._under_vault(session, rel):
            continue
        out[rel] = rel in tracked
    return out


def _size(path) -> int:
    try:
        return os.stat(path).st_size
    except OSError:
        return 0


def _clean_dir(rel_dir: str) -> str:
    rel_dir = (rel_dir or "").strip().strip("/")
    if rel_dir and (rel_dir.startswith(".") and rel_dir.split("/")[0] in (".", "..") or ".." in rel_dir.split("/")):
        raise PanelError(f"{rel_dir!r} isn't a folder in the tree")
    return f"{rel_dir}/" if rel_dir else ""


def code_children(session: Session, rel_dir: str) -> list[dict[str, Any]]:
    """One folder of the checkout: its folders, then its files, each with its size and whether it can be checked."""
    prefix = _clean_dir(rel_dir)
    files = checkout_files(session)
    dirs: dict[str, dict[str, Any]] = {}
    leaves: list[dict[str, Any]] = []
    repo = session.active_repo
    for rel, tracked in sorted(files.items()):
        if not rel.startswith(prefix):
            continue
        head, slash, _ = rel[len(prefix):].partition("/")
        if slash:
            d = dirs.setdefault(head, {"name": head, "path": f"{prefix}{head}/", "kind": "dir", "chars": 0,
                                       "files": 0, "untracked": 0})
            d["chars"] += _size(repo / rel)
            d["files"] += 1
            d["untracked"] += 0 if tracked else 1
            continue
        why = _secret_why(rel)
        chars = _size(repo / rel)
        leaves.append({"name": head, "path": rel, "kind": "file", "chars": chars, "tokens": context.tokens(chars),
                       "tracked": tracked, "checkable": why is None, "why": why})
    out = []
    for d in sorted(dirs.values(), key=lambda d: d["name"]):
        why = _secret_why(d["path"].rstrip("/"))
        if why is None:
            if not context.dir_files(session, d["path"])[0]:
                why = "no tracked file in it that Claude may read: a folder entry stands for tracked files only"
        d.update(tokens=context.tokens(d["chars"]), checkable=why is None, why=why, tracked=d["untracked"] == 0)
        out.append(d)
    return out + leaves


def note_children(session: Session, vault: str, rel_dir: str, checkable: bool = True) -> list[dict[str, Any]]:
    """One folder of a vault: its folders, then its notes, each note with its size and its ``code:`` links."""
    prefix = _clean_dir(rel_dir)
    root = session.vault_root(vault)
    dirs: dict[str, dict[str, Any]] = {}
    leaves: list[dict[str, Any]] = []
    for rel, _ in index.walk_markdown(root):
        if not rel.startswith(prefix):
            continue
        head, slash, _ = rel[len(prefix):].partition("/")
        if slash:
            d = dirs.setdefault(head, {"name": head, "path": f"{vault}:{prefix}{head}/", "kind": "dir", "chars": 0,
                                       "files": 0})
            d["chars"] += _size(root / rel)
            d["files"] += 1
            continue
        why = _secret_why(rel)
        try:
            text = (root / rel).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            text = ""
        links = tools.code_links(text) if why is None else []
        leaves.append({"name": head, "path": f"{vault}:{rel}", "kind": "note", "chars": len(text),
                       "tokens": context.tokens(len(text)), "checkable": checkable and why is None,
                       "why": why if why else (None if checkable else SHARED_WHY),
                       "code": [{"path": p, "exists": (session.active_repo / p).exists()} for p in links]})
    out = []
    for d in sorted(dirs.values(), key=lambda d: d["name"]):
        why = _secret_why(d["path"].partition(":")[2].rstrip("/"))
        # A set holds notes, never a note folder: a vault folder isn't checkable itself.
        d.update(tokens=context.tokens(d["chars"]), checkable=False,
                 why=why or ("a set holds notes, not note folders: check the notes in it" if checkable
                             else SHARED_WHY))
        out.append(d)
    return out + leaves


def tree(session: Session, root: str, rel_dir: str = "") -> dict[str, Any]:
    """One folder of one root: ``vault`` (the active project's notes), ``code`` (the checkout), or ``shared``."""
    if root == "code":
        children = code_children(session, rel_dir)
    elif root == "vault":
        children = note_children(session, session.active, rel_dir)
    elif root == "shared":
        children = note_children(session, SHARED_NAME, rel_dir, checkable=False)
    else:
        raise PanelError(f"no tree root {root!r}: one of {', '.join(ROOTS)}")
    return {"root": root, "dir": _clean_dir(rel_dir), "project": session.active, "children": children}


# The set ---------------------------------------------------------------------------------------------

def context_view(session: Session) -> dict[str, Any]:
    """The active set as /context shows it: each entry's size, the total, the soft cap, and the saved sets."""
    project = session.active
    current = context.active(project)
    saved = context.saved(project)
    changed = bool(current.name) and any(n == current.name and tuple(e) != current.entries for n, e, _ in saved)
    sizes, skipped = context.sizes(session, current.entries) if current.entries else ([], [])
    why = context.reasons(project)  # commit 16b: the picker's reason for an entry, shown on hover
    entries = [{"kind": s.entry.kind, "path": s.entry.path, "chars": s.chars, "tokens": context.tokens(s.chars),
                "files": s.files, "is_dir": s.entry.is_dir, "problems": list(s.problems),
                "reason": why.get(s.entry)} for s in sizes]
    total = sum(s.chars for s in sizes)
    cap = context.soft_cap(session)
    return {"project": project, "name": current.name, "changed_since": changed, "entries": entries,
            "skipped": skipped, "total_chars": total, "total_tokens": context.tokens(total), "soft_cap": cap,
            "over": total > cap,
            "saved": [{"name": n, "entries": len(e), "updated": u, "active": n == current.name}
                      for n, e, u in saved]}


def picks_view(session: Session) -> dict[str, Any]:
    """The Context tab's picker history (commit 16b), newest first: each request, DeepSeek's reply, its changes with
    their reasons, its status, and the ≈ token totals before and after against the soft cap."""
    cap = context.soft_cap(session)
    return {"project": session.active, "soft_cap": cap, "soft_cap_tokens": context.tokens(cap),
            "picks": [pk.as_dict() for pk in context.picks(session.active)]}


# Claude's reads ----------------------------------------------------------------------------------------

def reads_view(session: Session) -> dict[str, Any]:
    """The latest read window, as /context log shows it: refused reads, then outside reads (most characters first),
    then reads in the set; each path with its total characters, its tools, and its reasons."""
    project = session.active
    w = context.latest_window(project)
    if w is None:
        return {"project": project, "window": None, "refused": [], "outside": [], "inside": [],
                "budget": context._budget(session), "windows": [], "empty_text": describe.reads_empty(project),
                "inside_title": describe.INSIDE_TITLE}
    rows = context.reads(project, w.id)
    refused = context.reads(project, w.id, refused=True)
    current = context.active(project).entries
    groups: dict[bool, list[dict[str, Any]]] = {}
    for inside in (False, True):
        group: dict[tuple[str, str], dict[str, Any]] = {}
        for r in rows:
            if r.in_set != inside:
                continue
            g = group.setdefault((r.kind, r.target), {"kind": r.kind, "target": r.target, "chars": 0, "n": 0,
                                                      "tools": [], "reasons": []})
            g["chars"] += r.chars
            g["n"] += 1
            if r.tool not in g["tools"]:
                g["tools"].append(r.tool)
            if r.reason and r.reason not in g["reasons"]:
                g["reasons"].append(r.reason)
        ordered = sorted(group.values(), key=lambda g: (-g["chars"], g["target"]))
        for g in ordered:
            g["in_set_now"] = context.in_set(current, g["kind"], g["target"])
        groups[inside] = ordered
    return {"project": project,
            "windows": read_windows(session),  # commit 16c: every recent window, in sentences
            "empty_text": describe.reads_empty(project), "inside_title": describe.INSIDE_TITLE,
            "window": {"id": w.id, "opened_by": w.opened_by, "opened_at": w.opened_at, "pid": w.pid,
                       "reads": len(rows), "refused": len(refused)},
            "refused": [{"tool": r.tool, "kind": r.kind, "target": r.target, "refusal": r.refusal,
                         "reason": r.reason} for r in refused],
            "outside": groups[False], "inside": groups[True], "budget": context._budget(session)}


WINDOWS_SHOWN = 8


def _plan_in_window(project: str, start: str, end: str | None) -> str | None:
    """The title of the plan Claude built from this window's reads: of the plans submitted while it was open, the
    latest that recorded its reads (``context_used``), else the latest; None if there's none."""
    found: list[queue.Proposal] = []
    for p in queue.select(vault=project):
        if plans._parse_rel(p.rel_path) is None or p.source != "claude":
            continue
        if p.created_at >= start and (end is None or p.created_at < end):
            found.append(p)
    if not found:
        return None
    built = [p for p in found if plans.view(p.content, p.rel_path).context_used]
    best = max(built or found, key=lambda p: p.created_at)
    return plans.view(best.content, best.rel_path).title


def read_windows(session: Session) -> list[dict[str, Any]]:
    """Claude's reads grouped by read window, newest first (commit 16c): a heading sentence ("While planning
    “Add div command”, Claude read 4 files outside your set"), the refused reads first, then each outside read
    with its reasons, then what it read from the set."""
    project = session.active
    wins = context.windows(project, WINDOWS_SHOWN)
    current = context.active(project).entries
    out = []
    for i, w in enumerate(wins):
        end = wins[i - 1].opened_at if i > 0 else None
        rows = context.reads(project, w.id)
        refused = context.reads(project, w.id, refused=True)
        groups: dict[bool, dict[tuple[str, str], dict[str, Any]]] = {False: {}, True: {}}
        for r in rows:
            g = groups[r.in_set].setdefault((r.kind, r.target), {"target": r.target, "n": 0, "reasons": []})
            g["n"] += 1
            if r.reason and r.reason not in g["reasons"]:
                g["reasons"].append(r.reason)
        title = _plan_in_window(project, w.opened_at, end)
        out.append({
            "id": w.id, "opened_at": w.opened_at,
            "heading": describe.read_window_heading(title, len(groups[False]), len(refused), len(groups[True])),
            "refused": [describe.refused_sentence({"target": r.target, "refusal": r.refusal, "reason": r.reason})
                        for r in refused],
            "outside": [{"text": describe.read_group_sentence(g), "target": g["target"],
                         "in_set_now": context.in_set(current, kind, g["target"])}
                        for (kind, _t), g in groups[False].items()],
            "inside": [describe.read_group_sentence(g) for g in groups[True].values()],
            "count": len(groups[False]) + len(refused)})
    return out


# Plans -----------------------------------------------------------------------------------------------

def _row(p: queue.Proposal | None, content: str, rel_path: str, status: str,
         run: dict[str, Any] | None = None) -> dict[str, Any]:
    pv = plans.view(content, rel_path)
    fm = plans._fm_of(content)
    new = sum(d.is_new for d in pv.decisions)
    return {"id": p.id if p else None, "slug": pv.slug, "version": pv.version, "rel_path": rel_path,
            "status": status, "source": p.source if p else str(fm.get("source", "")), "tasks": len(pv.tasks),
            "new": new, "decisions": len(pv.decisions),
            "created": p.created_at if p else str(fm.get("created", "")),
            # commit 16c: the collapsed card, every word of it the server's (app/describe.py)
            "title": pv.title, "summary": pv.summary, "derived": pv.derived,
            "card": describe.plan_card(pv.title, pv.summary, status, pv.derived, len(pv.tasks), new, pv.version, run)}


def _note_content(session: Session, rel_path: str) -> str:
    try:
        return (session.active_vault / rel_path).read_text(encoding="utf-8")
    except OSError:
        return ""


def plans_view(session: Session) -> dict[str, Any]:
    """The list /plans shows: pending, then approved (with run status), then rejected and not yet revised, then
    closed (approved plans whose run branch was merged)."""
    listed = plans.list_plans(session)
    out: dict[str, Any] = {"project": session.active, "pending": [], "approved": [], "rejected": [], "closed": []}
    for e in listed["pending"]:
        p = queue.get(e["id"])
        out["pending"].append({**_row(p, p.content, p.rel_path, "pending"),
                               "earlier": [{"version": v["version"], "status": v["status"], "reason": v["reason"]}
                                           for v in e["chain"][:-1]]})
    for e in listed["rejected"]:
        p = queue.get(e["id"])
        out["rejected"].append({**_row(p, p.content, p.rel_path, "rejected"), "reason": e["rejection_reason"]})
    for e in listed["approved"]:
        p = queue.get(e["id"]) if e["id"] else None
        closed = bool(e.get("run") and e["run"].get("merged_sha"))
        status = "closed" if closed else "approved"
        row = {**_row(p, _note_content(session, e["rel_path"]), e["rel_path"], status, e.get("run")),
               "run": e.get("run")}
        out[status].append(row)
    return out


def _resolve_plan(session: Session, plan_id: str) -> tuple[queue.Proposal | None, str, str]:
    """(the proposal, its text, its rel_path) for a proposal id, or for an approved plan's rel_path."""
    try:
        p = queue.get(plan_id)
    except (queue.ProposalError, KeyError):
        p = None
    if p is not None:
        if p.vault != session.active or plans._parse_rel(p.rel_path) is None:
            raise PanelError(f"{plan_id} isn't a plan in {session.active}")
        text = _note_content(session, p.rel_path) if p.status == "applied" else p.content
        return p, text or p.content, p.rel_path
    if plans._parse_rel(plan_id) is not None and (session.active_vault / plan_id).is_file():
        return None, _note_content(session, plan_id), plan_id
    raise PanelError(f"no plan {plan_id!r} in {session.active}")


DIFF_DROP = ("created", "status", "supersedes")  # always differ between versions; noise in the diff


def canonical(text: str) -> str:
    """A plan as canonical YAML, for the version diff: its frontmatter (sorted keys, the always-different ones
    left out) and its body."""
    raw, _ = notes.split_frontmatter(text)
    fm = notes.load_frontmatter(raw)[0] if raw is not None else {}
    data = {k: v for k, v in fm.items() if k not in DIFF_DROP}
    data["body"] = plans.view(text, "plans/x-v1.md").body  # without the "# <slug> v<N>" title, which always differs
    return yaml.safe_dump(data, sort_keys=True, allow_unicode=True, width=100, default_flow_style=False)


def _version_texts(session: Session, slug: str, version: int) -> tuple[str, str] | None:
    """The texts of v<N-1> and v<N>, or None for a first version (or a chain with a gap)."""
    if version < 2:
        return None
    chain = {v.version: v for v in plans.versions(session, slug)}
    prev, cur = chain.get(version - 1), chain.get(version)
    if prev is None or cur is None:
        return None

    def text_of(v) -> str:
        if v.id:
            p = queue.get(v.id)
            return _note_content(session, p.rel_path) if p.status == "applied" else p.content
        return _note_content(session, v.rel_path)

    return text_of(prev), text_of(cur)


def _plan_dict(text: str, rel_path: str) -> dict[str, Any]:
    pv = plans.view(text, rel_path)
    return {"title": pv.title, "summary": pv.summary,
            "tasks": [{"id": t.id, "summary": t.summary, "files": t.files, "red_test": t.red_test,
                       "done_when": t.done_when, "max_iterations": t.max_iterations, "budget_usd": t.budget_usd,
                       "protected": t.protected, "agent": t.agent, "after": t.after, "goal": t.goal}
                      for t in pv.tasks],
            "decisions": [{"category": d.category, "choice": d.choice, "basis": d.basis} for d in pv.decisions]}


def version_changes(session: Session, slug: str, version: int) -> list[str]:
    """What changed from the previous version, in sentences (commit 16c); [] for a first version."""
    texts = _version_texts(session, slug, version)
    if texts is None:
        return []
    return describe.version_changes(_plan_dict(texts[0], f"plans/{slug}-v{version - 1}.md"),
                                    _plan_dict(texts[1], f"plans/{slug}-v{version}.md"))


def version_diff(session: Session, slug: str, version: int) -> list[dict[str, str]] | None:
    """The line diff of v<N-1> and v<N>'s canonical YAML, or None for a first version."""
    texts = _version_texts(session, slug, version)
    if texts is None:
        return None
    lines = difflib.unified_diff(canonical(texts[0]).splitlines(), canonical(texts[1]).splitlines(),
                                 f"{slug}-v{version - 1}", f"{slug}-v{version}", lineterm="", n=2)
    out = []
    for line in lines:
        kind = ("head" if line.startswith(("---", "+++", "@@")) else "add" if line.startswith("+")
                else "del" if line.startswith("-") else "same")
        out.append({"kind": kind, "text": line})
    return out


def approval_question(new: int, slug: str, version: int) -> str:
    """What /approve asks before it writes anything (and what the panel's tick answers)."""
    return (f"Accept {new} new decision{'s' if new != 1 else ''} as precedent? [y/N] " if new else
            f"Approve plan {slug}-v{version}? [y/N] ")


def plan_detail(session: Session, plan_id: str) -> dict[str, Any]:
    """One plan for the detail view: decisions (NEW first in importance, each with its basis and consequences),
    tasks, the context it was built from, and what changed from the previous version."""
    p, text, rel_path = _resolve_plan(session, plan_id)
    pv = plans.view(text, rel_path)
    status = "approved" if p is None or p.status == "applied" else p.status
    used = list(pv.context_used)
    new = sum(d.is_new for d in pv.decisions)
    run = planruns.summary_for(session.active, p.id) if p is not None and p.status == "applied" else None
    return {
        "id": p.id if p else None, "slug": pv.slug, "version": pv.version, "rel_path": rel_path, "status": status,
        "reason": p.status_reason if p and p.status == "rejected" else None,
        "source": p.source if p else str(plans._fm_of(text).get("source", "")),
        "created": p.created_at if p else None, "spec": pv.spec, "supersedes": pv.supersedes, "run": run,
        "decisions": [{"category": d.category, "choice": d.choice, "basis": d.basis, "new": d.is_new,
                       "consequences": d.consequences} for d in pv.decisions],
        "new": new, "question": approval_question(new, pv.slug, pv.version),
        "tasks": [{"id": t.id, "summary": t.summary, "files": list(t.files), "red_test": list(t.red_test),
                   "red_test_note": t.red_test_note, "done_when": t.done_when,
                   "max_iterations": t.max_iterations, "budget_usd": t.budget_usd, "protected": list(t.protected),
                   "agent": t.agent, "after": list(t.after), "goal": t.goal}
                  for t in pv.tasks],
        "context_used": {
            "outside": [{"target": str(u.get("note") or u.get("path")), "reason": u.get("reason")}
                        for u in used if not u.get("in_set")],
            "refused": [{"target": str(u.get("note") or u.get("path")), "tool": u.get("tool"),
                         "refusal": u.get("refusal"), "reason": u.get("reason")} for u in pv.refused_reads],
            "inside": [{"target": str(u.get("note") or u.get("path"))} for u in used if u.get("in_set")],
            "recorded": bool(used)},
        "body": pv.body,
        "diff": version_diff(session, pv.slug, pv.version),
        # Commit 16c: the readable view. Every sentence is app/describe.py's; the raw plan is behind View source.
        "title": pv.title, "summary": pv.summary, "derived": pv.derived,
        "card": describe.plan_card(pv.title, pv.summary, status, pv.derived, len(pv.tasks), new, pv.version, run),
        "decision_sentences": [{"new": d.is_new, "text": describe.decision_sentence(
            {"choice": d.choice, "basis": d.basis, "consequences": d.consequences})}
            for d in sorted(pv.decisions, key=lambda d: not d.is_new)],
        "task_sentences": [{"id": t.id, "text": describe.task_sentence({"summary": t.summary, "goal": t.goal,
                                                                        "done_when": t.done_when}),
                            "facts": describe.task_facts({"agent": t.agent, "after": t.after, "files": t.files,
                                                          "red_test": t.red_test,
                                                          "red_test_note": t.red_test_note,
                                                          "max_iterations": t.max_iterations,
                                                          "budget_usd": t.budget_usd, "protected": t.protected})}
                           for t in pv.tasks],
        "reads_text": {
            "heading": describe.plan_reads_heading(sum(1 for u in used if not u.get("in_set")),
                                                   len(pv.refused_reads), bool(used)),
            "refused": [describe.refused_sentence({"target": u.get("note") or u.get("path"),
                                                   "refusal": u.get("refusal"), "reason": u.get("reason")})
                        for u in pv.refused_reads],
            "outside": [describe.read_sentence(str(u.get("note") or u.get("path")), u.get("reason"))
                        for u in used if not u.get("in_set")],
            "inside": [str(u.get("note") or u.get("path")) for u in used if u.get("in_set")],
            "inside_text": describe.inside_reads(sum(1 for u in used if u.get("in_set")))},
        "reason_text": describe.rejected_line(p.status_reason) if p and p.status == "rejected" else None,
        "question_text": describe.approval_tick(new),
        "spec_text": describe.SPEC_LABEL, "supersedes_text": describe.SUPERSEDES_LABEL,
        "changes": version_changes(session, pv.slug, pv.version),
        "source": text,
    }


# Runs (commit 14c) --------------------------------------------------------------------------------------

def _plan_title(change_id: str | None, slug: str) -> str:
    try:
        p = queue.get(change_id) if change_id else None
    except (queue.ProposalError, KeyError):
        p = None
    return plans.view(p.content, p.rel_path).title if p is not None else plans.derived_title(slug)


def runs_view(session: Session, live_run: str | None = None) -> dict[str, Any]:
    """What /runs and read_runs show, for every plan run in the project (newest first), plus approved plans that
    haven't run. ``live_run`` is the run this front end is running now; another running run is in another process.
    Run and Resume are offered by ``planrun.refusal``, the same rules the server checks."""
    from daedalus.terminal import planrun  # the terminal side: tasks' loop state and the launch rules

    planrun.reconcile_merged(session)
    out: dict[str, Any] = {"project": session.active, "runs": [], "ready": [],
                           "ready_title": "Approved, not run yet", "runs_title": "Runs"}
    for run in sorted(planruns.runs(session.active), key=lambda r: (r.started_at, r.id), reverse=True):
        limits: dict[str, dict[str, Any]] = {}
        try:
            for f in planrun._task_fields(session, queue.get(run.plan_change_id)):
                limits[str(f.get("id"))] = {"max_iterations": f.get("max_iterations"), "budget_usd": f.get("budget_usd")}
        except (queue.ProposalError, OSError):
            pass
        ref = f"{run.slug}-v{run.version}"
        resumable = run.status == "stopped" and run.stop_reason in queue.RESUMABLE and not run.closed
        why_not = planrun.refusal(session, ref, resume=True) if resumable else None
        tasks = []
        for t in planruns.tasks(run.id):
            s = planrun.task_summary(session, t, limits.get(t.task_id))
            row = {k: s.get(k) for k in ("id", "summary", "status", "stop_reason", "iterations",
                                          "max_iterations", "cost_usd", "budget_usd", "resumed",
                                          "satisfied_at_base", "checkin", "question", "note", "log")}
            # commit 16c: the task, its iterations and its guards as sentences (app/describe.py)
            row["sentence"] = describe.task_run_sentence(row)
            row["iteration_sentences"] = [describe.iteration_sentence(i) for i in s.get("iteration_summaries") or []]
            row["guards"] = describe.guard_checklist(s.get("guards") or [])
            tasks.append(row)
        out["runs"].append({
            "id": run.id, "plan": ref, "slug": run.slug, "version": run.version, "branch": run.branch,
            "wt_slug": run.wt_slug, "status": run.status, "stop_reason": run.stop_reason, "stop_text": run.stop_text,
            "merged_sha": run.merged_sha, "closed": run.closed, "started_at": run.started_at,
            "ended_at": run.ended_at, "here": run.id == live_run,
            "elsewhere": run.status == "running" and run.id != live_run,
            "resumable": resumable, "failed": run.status == "failed",
            "resume_blocked": why_not, "tasks": tasks})
        r = out["runs"][-1]
        r["title"] = _plan_title(run.plan_change_id, run.slug)
        r["line"] = describe.run_line(r["title"], r)
        r["note"] = describe.run_note(r)
    for e in plans.list_plans(session)["approved"]:
        if e.get("run") is None and e.get("id"):
            ref = f"{e['slug']}-v{e['version']}" if e.get("version") else e["slug"]
            title = _plan_title(e["id"], e["slug"])
            out["ready"].append({"id": e["id"], "plan": ref, "slug": e["slug"], "version": e.get("version"),
                                 "run_blocked": planrun.refusal(session, ref, resume=False), "title": title,
                                 "line": f"{title}: approved, not run yet"})
    return out


SEVERITY_RANK = {"error": 0, "warning": 1, "info": 2}


def lint_groups(findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Lint's findings grouped by note, not by check (commit 16c): one line per note ("storage-layer.md: 1 broken
    link, 1 code path that doesn't exist yet"), each finding a sentence with its fix. Worst notes first."""
    groups: dict[str, dict[str, Any]] = {}
    for f in findings:
        where = f"{f['vault']}:{f['path']}"
        g = groups.setdefault(where, {"where": where, "ref": f.get("ref"), "obsidian": f.get("obsidian"),
                                      "findings": [], "worst": "info"})
        g["findings"].append({**f, "sentence": describe.lint_finding_sentence(f)})
        if SEVERITY_RANK.get(f["severity"], 2) < SEVERITY_RANK[g["worst"]]:
            g["worst"] = f["severity"]
    out = sorted(groups.values(), key=lambda g: (SEVERITY_RANK[g["worst"]], g["where"]))
    for g in out:
        g["line"] = describe.lint_group_line(g["where"].split(":", 1)[1], g["findings"])
    return out


# Worktrees (commit 14c) ---------------------------------------------------------------------------------

DIFF_CAP = 200 * 1024  # characters of diff the panel shows; the rest is listed by file name


def worktrees_view(session: Session) -> dict[str, Any]:
    """What /wt list shows: each worktree's branch, how far it is ahead of and behind your checkout's HEAD, whether
    it's merged, whether it has uncommitted changes, and the plan run it belongs to."""
    from daedalus.core import worktree

    repo = session.active_repo
    rows = []
    for w in worktree.list_worktrees(session.registry, session.active):
        behind = merged = None
        if w.branch and w.state == "ok":
            try:
                behind = int(tools.git(repo, "rev-list", "--count", f"{w.branch}..HEAD").strip())
            except Exception:  # noqa: BLE001 - a branch git can't count: shown as unknown
                behind = None
            merged = w.ahead == 0
        run, own = planruns.for_worktree(session.active, w.slug) if w.slug else None, None
        if run is None and w.slug and (found := planruns.for_task_worktree(session.active, w.slug)) is not None:
            run, own = found  # commit 18c: a task's own copy, which joins its plan by itself and never merges here
        rows.append({"slug": w.slug, "branch": w.branch, "path": w.path, "ahead": w.ahead, "behind": behind,
                     "merged": merged, "dirty": w.dirty, "state": w.state, "task": own,
                     "needs_force": bool((w.ahead or 0) > 0 or w.dirty),
                     "run": None if run is None else {"id": run.id, "plan": f"{run.slug}-v{run.version}",
                                                      "status": run.status, "stop_reason": run.stop_reason,
                                                      "closed": run.closed}})
        rows[-1]["line"] = describe.worktree_line(rows[-1])  # commit 16c
    return {"project": session.active, "worktrees": rows, "empty_text": "No worktrees."}


def diff_files(text: str, cap: int = DIFF_CAP) -> dict[str, Any]:
    """A unified diff split by file, each line classed (meta, hunk, add, del, same), at most ``cap`` characters
    shown: the files past it are named, not shown. The text is raw here; the server cleans it."""
    files: list[dict[str, Any]] = []
    for line in text.splitlines():
        if line.startswith("diff --git "):
            parts = line.split(" b/", 1)
            files.append({"path": parts[1] if len(parts) == 2 else line[11:], "lines": [], "chars": 0})
            kind = "meta"
        elif not files:
            continue
        elif line.startswith("@@"):
            kind = "hunk"
        elif line.startswith(("+++", "---", "index ", "new file", "deleted file", "similarity", "rename ", "Binary")):
            kind = "meta"
        elif line.startswith("+"):
            kind = "add"
        elif line.startswith("-"):
            kind = "del"
        else:
            kind = "same"
        files[-1]["lines"].append({"kind": kind, "text": line})
        files[-1]["chars"] += len(line) + 1
    shown, left_out, used = [], [], 0
    for f in files:
        if used >= cap:
            left_out.append(f["path"])
            continue
        kept = []
        for line in f["lines"]:
            if used + len(line["text"]) + 1 > cap:
                break
            used += len(line["text"]) + 1
            kept.append(line)
        shown.append({"path": f["path"], "lines": kept, "truncated": len(kept) < len(f["lines"])})
        if len(kept) < len(f["lines"]):
            used = cap  # the rest are named, not shown
    cut = bool(left_out) or any(f["truncated"] for f in shown)
    return {"files": shown, "left_out": left_out, "cut": cut, "chars": used, "cap": cap}


def worktree_diff(session: Session, slug: str) -> dict[str, Any]:
    from daedalus.core import worktree

    worktree.check_slug(slug)
    return {"slug": slug, **diff_files(worktree.diff(session.registry, session.active, slug))}


# A note, for the drawer ----------------------------------------------------------------------------------

def link_target(link: str) -> str:
    """A wikilink's target, without brackets, alias, or heading."""
    s = link.strip()
    if s.startswith("[[") and s.endswith("]]"):
        s = s[2:-2]
    return s.split("|", 1)[0].split("#", 1)[0].strip()


def note(session: Session, ref: str) -> dict[str, Any]:
    """A note by ``vault:path`` or wikilink target, read through the path policy as a Claude-facing session
    (so the secrets list applies here too). The text is returned raw: the server renders it safely."""
    claude = _claude(session)
    target = link_target(ref)
    if not target:
        raise PanelError("name a note")
    try:
        m = tools.resolve_ref(claude, target)
        auth = authorize(session.vault_root(m.vault) / m.rel_path, Op.READ, claude)
    except PolicyError as e:
        raise PanelError(f"{target}: refused by rule {e.rule}: {e.reason}") from None
    except tools.RefError as e:
        raise PanelError(str(e)) from None
    text = auth.path.read_text(encoding="utf-8")
    raw, body = notes.split_frontmatter(text)
    fm = notes.load_frontmatter(raw)[0] if raw is not None else {}
    return {"ref": f"{m.vault}:{m.rel_path}", "vault": m.vault, "rel_path": m.rel_path, "path": str(auth.path),
            "frontmatter": fm if isinstance(fm, dict) else {}, "body": body}


__all__ = ["ROOTS", "PanelError", "runs_view", "worktrees_view", "worktree_diff", "diff_files", "tree", "context_view", "reads_view", "plans_view", "plan_detail", "note",
           "approval_question", "canonical", "version_diff", "checkout_files"]
