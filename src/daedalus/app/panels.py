"""What more than one part of the page shows (commit 14b): Claude's set, what Claude read, a plan in detail, the
worktrees, and a note for the drawer. Read-only: every change the page makes is a slash command, dispatched through
the one registry (``commands.REGISTRY``), so nothing here is a new way to change anything.

The REPL's ``/context``, ``/context log`` and the plans' version diff use the same functions, so both front ends
show the same numbers.
"""

from __future__ import annotations

import difflib
import hashlib
from dataclasses import replace
from typing import Any

import yaml

from daedalus.core import context, freenotes, notes, plans, planruns, queue, roles, tools
from daedalus.core.policy import Op, PolicyError, authorize
from daedalus.core.session import Session

from . import describe


class PanelError(ValueError):
    """A panel asked for something that isn't there or can't be shown; the message says which."""


def _claude(session: Session) -> Session:
    return session if session.deny_secrets else replace(session, deny_secrets=True)


# The checkout -------------------------------------------------------------------------------------------

def checkout_files(session: Session) -> dict[str, bool]:
    """Every file in the checkout the graph and the picker may show, mapped to whether git tracks it: tracked files
    plus untracked ones that aren't ignored. Never .git, .obsidian, or the checkout's vault/."""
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
                "reason": why.get(s.entry), "paths": list(s.paths)} for s in sizes]
    total = sum(s.chars for s in sizes)
    cap = context.soft_cap(session)
    return {"project": project, "name": current.name, "changed_since": changed, "entries": entries,
            "skipped": skipped, "total_chars": total, "total_tokens": context.tokens(total), "soft_cap": cap,
            "over": total > cap,
            "saved": [{"name": n, "entries": len(e), "updated": u, "active": n == current.name}
                      for n, e, u in saved]}


# Claude's reads ----------------------------------------------------------------------------------------

def reads_view(session: Session) -> dict[str, Any]:
    """The latest read window, as /context log shows it: refused reads, then outside reads (most characters first),
    then reads in the set; each path with its total characters, its tools, and its reasons."""
    project = session.active
    w = context.latest_window(project)
    if w is None:
        return {"project": project, "window": None, "refused": [], "outside": [], "inside": [],
                "budget": context._budget(session)}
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
            "window": {"id": w.id, "opened_by": w.opened_by, "opened_at": w.opened_at, "pid": w.pid,
                       "reads": len(rows), "refused": len(refused)},
            "refused": [{"tool": r.tool, "kind": r.kind, "target": r.target, "refusal": r.refusal,
                         "reason": r.reason} for r in refused],
            "outside": groups[False], "inside": groups[True], "budget": context._budget(session)}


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
            "tasks": [{"id": t.id, "summary": t.summary, "files": t.files, "red_test": t.red_test, "may_pass": t.may_pass,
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
        "created": p.created_at if p else None, "spec": pv.spec, "supersedes": pv.supersedes, "run": run,
        "decisions": [{"category": d.category, "choice": d.choice, "basis": d.basis, "new": d.is_new,
                       "consequences": d.consequences} for d in pv.decisions],
        "new": new, "question": approval_question(new, pv.slug, pv.version),
        "tasks": [{"id": t.id, "summary": t.summary, "files": list(t.files), "red_test": list(t.red_test),
                   "may_pass": [list(x) for x in t.may_pass], "red_test_note": t.red_test_note, "done_when": t.done_when,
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
                                                          "red_test": t.red_test, "may_pass": t.may_pass,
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


# Worktrees (commit 14c) ---------------------------------------------------------------------------------

DIFF_CAP = 200 * 1024  # characters of diff the panel shows; the rest is listed by file name


def worktrees_view(session: Session) -> dict[str, Any]:
    """What /wt list shows: each worktree's branch, how far it is ahead of and behind your checkout's HEAD, whether
    it's merged, whether it has uncommitted changes, and the plan run it belongs to."""
    from daedalus.core import worktree
    from daedalus.terminal import closing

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
                     "needs_force": bool((w.ahead or 0) > 0 or w.dirty or (
                         run is not None and own is None and any(c.unsaved for c in closing.copies(session, run)))),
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
    data = auth.path.read_bytes()
    raw, body = notes.split_frontmatter(data.decode("utf-8"))
    fm = notes.load_frontmatter(raw)[0] if raw is not None else {}
    w = freenotes.unchecked(m.vault, m.rel_path) if m.vault == session.active else None
    last = freenotes.undoable(m.vault, m.rel_path, data) if m.vault == session.active else None
    names = {r.slug: r.name for r in roles.load(session)}
    return {"ref": f"{m.vault}:{m.rel_path}", "undo": None if last is None else {  # commit 21c: Undo in the drawer too
                "id": last.change_id, "text": describe.agent_wrote(names.get(last.role, last.role)), "button": describe.UNDO}, "unchecked": None if w is None else {  # what Mark as checked is about
                "text": describe.unchecked(names.get(w.role, w.role)), "button": describe.MARK_CHECKED,
                "seen": hashlib.sha256(data).hexdigest()[:12]}, "vault": m.vault, "rel_path": m.rel_path, "path": str(auth.path),
            "frontmatter": fm if isinstance(fm, dict) else {}, "body": body}


__all__ = ["PanelError", "worktrees_view", "diff_files", "context_view", "reads_view", "plan_detail", "note",
           "approval_question", "canonical", "version_diff", "checkout_files"]
