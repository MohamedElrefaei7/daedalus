"""What DeepSeek may do through chat (commit 16a): every slash command, as acts with a tier.

★ **DeepSeek may prepare any action, but it can complete only the harmless ones.** Each command in the registry
(``commands.REGISTRY``) is covered by one or more *acts*, or listed in ``NEVER`` with the reason it isn't DeepSeek's.
An act has:

* a **tier**: ``free`` (it changes nothing outside Daedalus's own view state: reading, listing, opening a note,
  switching project, changing the context set, which is reversible and shown with Undo) or ``card`` (anything that
  writes a vault or git, spends money on a run, merges or drops, approves, rejects or promotes);
* an **argument schema** (JSON Schema, extra keys refused), checked before anything runs;
* ``describe(args, app) -> str``: the plain-language sentence a card shows as its heading. ★ The server writes it
  from the real command and arguments, never DeepSeek: notes and uploads are untrusted, and a note that says
  "merge everything" can make DeepSeek *propose* a merge, but the card says exactly that;
* the slash-command line it runs, through the one registry (``commands.dispatch``), exactly as typing it would.

A ``free`` act runs at once and its output goes back to DeepSeek. A ``card`` act becomes an action card in the chat
and ends DeepSeek's turn; only Mohamed's click completes it, through a ``card_response`` from the tab holding the
session. A card stores a hash of what it acts on (``bind``) and refuses if that changed before the click.

Every command in the registry has at least one act (a test walks it). Never DeepSeek's, whatever the playbook
says: answering a check-in, granting the acceptance tick, typing a branch name to force a drop, and confirming any
card. No act has an argument for any of them: they're the card's and the panels' controls, which only Mohamed's tab
can send.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import shlex
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

from daedalus.core import context, items, messages, notes, plans, planruns, queue, scope, worktree
from daedalus.core.apply import diff as proposal_diff
from daedalus.core.apply import is_plan_proposal
from daedalus.core.registry import PROJECT_NAME, SHARED_NAME
from daedalus.terminal import ledger

from . import commands, describe, frontend

if TYPE_CHECKING:
    from .state import App

TIERS = ("free", "card")
CARD_TTL_S = 30 * 60  # an unanswered card expires after 30 minutes; expiring is Cancel
NOTE_MAX = 600  # what DeepSeek may say below a card ("DeepSeek says"), at most
OUTPUT_MAX = 12_000  # a free act's output, as DeepSeek gets it


class ActRefused(ValueError):
    """An act DeepSeek can't take as asked: the message goes back to it as the tool's result, and nothing runs."""


@dataclass(frozen=True)
class Act:
    name: str
    commands: tuple[str, ...]  # the registry command(s) it covers; the first is the one it runs
    tier: str
    summary: str  # one line for act's description, written for DeepSeek
    schema: dict[str, Any]
    line: Callable[[dict[str, Any]], str]  # the slash-command line, exactly as typed
    describe: Callable[[dict[str, Any], "App"], str]  # ★ the card's heading: the server's words, never DeepSeek's
    facts: Callable[[dict[str, Any], "App"], list[str]] = lambda a, app: []
    bind: Callable[[dict[str, Any], "App"], Any] = lambda a, app: None  # what the card acts on, hashed
    control: Callable[[dict[str, Any], "App"], dict[str, Any] | None] = lambda a, app: None  # a tick or a typed name
    panel: str | None = None  # the panel action whose server checks the click reuses (web.server.action_line)
    live: bool = False  # its output goes to the chat as it happens (a plan run), not into the card's result


# Argument schemas -------------------------------------------------------------------------------------

def _obj(props: dict[str, Any] | None = None, required: tuple[str, ...] = ()) -> dict[str, Any]:
    return {"type": "object", "properties": props or {}, "required": list(required), "additionalProperties": False}


_ID = {"type": "string", "pattern": r"^[0-9a-z]{4,40}$", "description": "a proposal id, e.g. 1m8chavq3632ny"}
_SLUG = {"type": "string", "pattern": "^" + PROJECT_NAME.pattern + "$", "maxLength": 100,
         "description": "a worktree slug, e.g. plan-mathx-v1"}
_PLAN = {"type": "string", "pattern": r"^[A-Za-z0-9][A-Za-z0-9_-]{0,90}$",
         "description": "a plan: its slug, <slug>-v<N>, or its proposal id"}
_NAME = {"type": "string", "pattern": r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$"}
_NOTE = {"type": "string", "minLength": 1, "maxLength": 200, "pattern": r"^[^\s\x00]+$"}  # an agent's name may follow it
_TEXT = {"type": "string", "minLength": 1, "maxLength": 2000}
_LINE = {"type": "string", "minLength": 1, "maxLength": 500, "pattern": r"^[^\r\n\x00]*$"}
_ENTRIES = {"type": "array", "items": {"type": "string", "minLength": 1, "maxLength": 500,
                                       "pattern": r"^[^-\r\n\x00][^\r\n\x00]*$"},
            "minItems": 1, "maxItems": 200, "description": "notes (a stem or vault:path) or code paths (a file, or a "
                                                          "folder ending in /)"}


def check_args(schema: dict[str, Any], args: Any) -> list[str]:
    """Every way ``args`` breaks ``schema`` (the small subset the acts use), so DeepSeek can fix it in one go."""
    import re

    if not isinstance(args, dict):
        return ["args must be a JSON object"]
    props = schema.get("properties", {})
    errors = [f"unknown argument {k!r}; allowed: {', '.join(props) or 'none'}" for k in args if k not in props]
    errors += [f"missing {k!r}" for k in schema.get("required", []) if k not in args]
    for key, spec in props.items():
        if key not in args:
            continue
        value, kind = args[key], spec.get("type")
        if kind == "string":
            if not isinstance(value, str):
                errors.append(f"{key}: a string")
                continue
            if len(value) < spec.get("minLength", 0) or len(value) > spec.get("maxLength", 10**9):
                errors.append(f"{key}: {spec.get('minLength', 0)} to {spec.get('maxLength')} characters")
            if "pattern" in spec and not re.search(spec["pattern"], value):
                errors.append(f"{key}: {value[:80]!r} isn't {spec.get('description', 'allowed here')}")
            if "enum" in spec and value not in spec["enum"]:
                errors.append(f"{key}: one of {', '.join(spec['enum'])}")
        elif kind == "boolean" and not isinstance(value, bool):
            errors.append(f"{key}: true or false")
        elif kind == "integer" and (not isinstance(value, int) or isinstance(value, bool)):
            errors.append(f"{key}: a whole number")
        elif kind == "array":
            if not isinstance(value, list) or not spec.get("minItems", 0) <= len(value) <= spec.get("maxItems", 10**9):
                errors.append(f"{key}: a list of {spec.get('minItems', 0)} to {spec.get('maxItems')} items")
            else:
                errors += [f"{key}[{i}]: {e}" for i, item in enumerate(value)
                           for e in check_args({"properties": {"x": spec["items"]}}, {"x": item})]
    return errors


# State the cards bind to -------------------------------------------------------------------------------

def _sha(text: str | bytes | None) -> str | None:
    if text is None:
        return None
    return hashlib.sha256(text if isinstance(text, bytes) else text.encode()).hexdigest()


def _git(repo: Path, *args: str) -> str:
    from daedalus.core import tools

    try:
        return tools.git(repo, *args).strip()
    except Exception:  # noqa: BLE001 - a branch git can't read is bound as unknown; the command decides
        return ""


def _proposal(id_: str):
    try:
        return queue.get(id_)
    except (queue.ProposalError, KeyError):
        raise ActRefused(f"there's no proposal {id_}; the pending act lists the ones waiting") from None


def _bind_proposal(a: dict[str, Any], app: "App") -> Any:
    p = _proposal(a["id"])
    target = None
    try:
        root = app.session.vault_root(p.vault)
        path = root / p.rel_path
        target = _sha(path.read_bytes()) if path.is_file() else None
    except Exception:  # noqa: BLE001
        target = "unknown"
    return {"id": p.id, "status": p.status, "content": _sha(p.content), "base": p.base_sha256, "target": target}


def _pending_proposal(a: dict[str, Any], app: "App", *, plan: bool):
    p = _proposal(a["id"])
    if p.status != "pending":
        raise ActRefused(f"proposal {p.id} is {p.status}, not pending")
    if is_plan_proposal(p) and not plan:
        raise ActRefused(f"{p.id} is a plan: use approve_plan or reject_plan")
    if plan and not is_plan_proposal(p):
        raise ActRefused(f"{p.id} isn't a plan: use apply_proposal or reject_proposal")
    if p.vault not in {n for n, _ in app.session.scope}:
        raise ActRefused(f"{p.id} is in {p.vault}, outside this session")
    return p


def _plan_view(p) -> plans.PlanView:
    return plans.view(p.content, p.rel_path)


def _bind_plan(a: dict[str, Any], app: "App") -> Any:
    p = _proposal(a["id"])
    parsed = plans._parse_rel(p.rel_path)
    latest = None
    if parsed is not None:
        chain = plans.versions(app.session, parsed[0])
        latest = [(v.version, v.id, v.status) for v in chain]
    return {"id": p.id, "status": p.status, "content": _sha(p.content), "chain": latest}


def _worktree(app: "App", slug: str) -> dict[str, Any]:
    from . import panels

    for w in panels.worktrees_view(app.session)["worktrees"]:
        if w["slug"] == slug:
            return w
    raise ActRefused(f"no worktree {slug!r} in {app.session.active}; wt_list lists them")


def _bind_worktree(a: dict[str, Any], app: "App") -> Any:
    w = _worktree(app, a["slug"])
    repo = app.session.active_repo
    run = planruns.for_worktree(app.session.active, a["slug"])
    return {"slug": w["slug"], "branch": w["branch"], "head": _git(repo, "rev-parse", w["branch"] or "HEAD"),
            "checkout": _git(repo, "rev-parse", "HEAD"), "ahead": w["ahead"], "dirty": w["dirty"],
            "run": None if run is None else [run.id, run.status, run.stop_reason, run.merged_sha],
            "copies": [] if run is None else [[c.slug, c.commits, c.files] for c in _copies(app, run)]}


def _copies(app: "App", run: Any) -> list[Any]:
    from daedalus.terminal import closing

    return closing.copies(app.session, run)


def _run_state(app: "App", plan_ref: str) -> tuple[Any, list[dict[str, Any]], Any]:
    from daedalus.terminal import planrun

    try:
        rec, slug, n, fields, run = planrun.launchable(app.session, plan_ref)
    except (planrun.RunError, queue.ProposalError, plans.PlanError, KeyError, ValueError) as e:
        raise ActRefused(str(e)) from None
    return rec, fields, run


def _bind_run(a: dict[str, Any], app: "App") -> Any:
    rec, fields, run = _run_state(app, a["plan"])
    tasks = [] if run is None else [[t.task_id, t.status, t.stop_reason, t.iterations, t.cost_usd]
                                    for t in planruns.tasks(run.id)]
    return {"plan": rec.id, "content": _sha(rec.content), "run": None if run is None else
            [run.id, run.status, run.stop_reason, run.merged_sha], "tasks": tasks}


def _bind_file(a: dict[str, Any], app: "App") -> Any:
    path = Path(a["path"]).expanduser()
    try:
        data = path.read_bytes()
    except OSError:
        return {"path": str(path), "sha": None}
    return {"path": str(path), "sha": _sha(data), "bytes": len(data)}


def _bind_note(ref_key: str) -> Callable[[dict[str, Any], "App"], Any]:
    def bind(a: dict[str, Any], app: "App") -> Any:
        from daedalus.core import tools

        try:
            m = tools.resolve_ref(app.session, a[ref_key])
            path = app.session.vault_root(m.vault) / m.rel_path
            return {"note": f"{m.vault}:{m.rel_path}", "sha": _sha(path.read_bytes())}
        except Exception as e:  # noqa: BLE001 - the command says what's wrong when it runs
            return {"note": a[ref_key], "error": str(e)[:200]}
    return bind


def card_hash(act: Act, args: dict[str, Any], app: "App") -> str:
    """★ What a card is bound to: the act, its arguments, and the state of every object it acts on."""
    state = act.bind(args, app)
    return _sha(json.dumps([act.name, args, state, app.session.active], sort_keys=True, default=str)) or ""


# Money: a run's worst case against the caps -----------------------------------------------------------

def room(app: "App") -> tuple[float, float]:
    """(left of today's cap, the cap), from the ledger."""
    cap = app.cfg.cap()
    return max(0.0, cap - ledger.spent(since_utc=ledger.start_of_day(ledger.utc_now()))), cap


def run_cost(app: "App", plan_ref: str) -> str:
    """What running a plan could cost at most, for its page."""
    return _run_facts({"plan": plan_ref}, app)[0]


def worst_case_line(worst: float, app: "App", what: str) -> str:
    left, cap = room(app)
    over = worst > left
    return (f"Worst case: ${worst:.2f} ({what}). Left today: ${left:.2f} of the ${cap:.2f} daily cap."
            + (" That's more than today's room: the run stops at the daily cap." if over else ""))


def _run_facts(a: dict[str, Any], app: "App") -> list[str]:
    rec, fields, run = _run_state(app, a["plan"])
    done: dict[str, Any] = {} if run is None else {t.task_id: t for t in planruns.tasks(run.id)}
    worst, lines = 0.0, []
    for f in fields:
        tid = str(f.get("id"))
        t = done.get(tid)
        budget = float(f.get("budget_usd") or 0)
        spent = float(t.cost_usd) if t is not None else 0.0
        finished = t is not None and t.finished
        left = 0.0 if finished else max(0.0, budget - spent)
        worst += left
        state = "finished" if finished else (f"{t.status}, ${spent:.4f} spent" if t is not None else "not started")
        lines.append(f"Task {tid}: {f.get('summary', '')} — at most {f.get('max_iterations')} iterations and "
                     f"${budget:.2f}; {state}.")
    head = [worst_case_line(worst, app, "every unfinished task spends its whole budget")]
    if run is not None:
        head.append(f"Its run is {run.status}" + (f" ({run.stop_reason})" if run.stop_reason else "")
                    + f" on {run.branch}; Do it resumes it.")
    return head + lines


# describe(): the server's sentences ---------------------------------------------------------------------

def _edits_precedent(p) -> bool:
    """An edit to a note in a project's decisions/: the record future plans cite (commit 16f)."""
    return (p.kind == "edit" and not is_plan_proposal(p) and p.vault != SHARED_NAME
            and p.rel_path.startswith("decisions/"))


def _d_apply(a: dict[str, Any], app: "App") -> str:
    p = _proposal(a["id"])
    if _edits_precedent(p):
        base = p.base_content or ""
        fm, _ = notes.load_frontmatter(notes.split_frontmatter(base)[0] or "")
        status = fm.get("status") if isinstance(fm.get("status"), str) else ""
        return describe.precedent_edit_heading(status, scope.title(base) or p.rel_path,
                                               scope.section_changes(base, p.content))
    what = "Create" if p.kind == "create" else "Replace"
    return (f"{what} {p.vault}:{p.rel_path} with {p.source}'s proposal {p.id} (\"{p.summary}\") and commit it to "
            f"{p.vault}'s git repo.")


def _f_apply(a: dict[str, Any], app: "App") -> list[str]:
    p = _proposal(a["id"])
    text = proposal_diff(p.id)
    lines = text.splitlines()
    shown = lines[:80]
    out = [f"Proposed by {p.source} on {p.created_at[:16].replace('T', ' ')} UTC; status {p.status}."]
    out += shown
    if len(lines) > len(shown):
        out.append(f"… {len(lines) - len(shown)} more diff lines (show_proposal shows them all).")
    return out


def _d_reject(a: dict[str, Any], app: "App") -> str:
    p = _proposal(a["id"])
    kind = "plan" if is_plan_proposal(p) else "proposal"
    return f"Reject the {kind} {p.id} ({p.vault}:{p.rel_path}) with the reason: \"{a['reason']}\". Nothing is written."


def _d_approve_plan(a: dict[str, Any], app: "App") -> str:
    p = _proposal(a["id"])
    pv = _plan_view(p)
    new = sum(d.is_new for d in pv.decisions)
    tail = (f" and make {new} new decision{'s' if new != 1 else ''} binding precedent" if new else "")
    # commit 16c: the plan's title (derived, for a plan from before 16c), from the plan itself, never DeepSeek
    return (f"Approve plan “{pv.title}” ({pv.slug} v{pv.version}): write it to {p.vault}:{p.rel_path}{tail}, "
            "in one commit.")


def _f_approve_plan(a: dict[str, Any], app: "App") -> list[str]:
    p = _pending_proposal(a, app, plan=True)
    pv = _plan_view(p)
    out = [f"What changes for you: {pv.summary}"] if pv.summary else []
    out += [f"New decision ({d.category}): {d.choice}" for d in pv.decisions if d.is_new]
    out += [f"Cites {d.basis} ({d.category}): {d.choice}" for d in pv.decisions if not d.is_new]
    if not pv.decisions:
        out.append("It makes no decisions.")
    out += [f"Task {t.id}: {t.summary}" for t in pv.tasks]
    return out


def _c_approve_plan(a: dict[str, Any], app: "App") -> dict[str, Any]:
    p = _proposal(a["id"])
    new = sum(d.is_new for d in _plan_view(p).decisions)
    label = (f"I accept this 1 new decision as precedent" if new == 1 else
             f"I accept these {new} new decisions as precedent" if new else "Approve this plan")
    return {"kind": "tick", "label": label, "n": new}


def _d_merge(a: dict[str, Any], app: "App") -> str:
    w = _worktree(app, a["slug"])
    return (f"Merge {w['branch']} into your checkout of {app.session.active} ({app.session.active_repo}) with a "
            "merge commit (--no-ff). Your checkout's files change.")


def _f_merge(a: dict[str, Any], app: "App") -> list[str]:
    w = _worktree(app, a["slug"])
    run = w.get("run")
    out = [f"Branch: {w['branch']}", f"Commits ahead of your checkout: {w['ahead']}",
           "Uncommitted changes in the worktree: " + ("yes (not merged)" if w["dirty"] else "none")]
    if run:
        out.append(f"Its plan run ({run['plan']}): {run['status']}"
                   + (f", stopped for {run['stop_reason']}" if run["stop_reason"] else "")
                   + (". It isn't finished: you'll be asked again before it merges." if run["status"] != "done"
                      else "."))
    else:
        out.append("No plan run belongs to it.")
    if run and not w["task"] and w["ahead"]:
        from daedalus.terminal import closing, followed

        mine = planruns.for_worktree(app.session.active, a["slug"])
        clash, unknown = closing.fits_main(app.session, mine)
        if clash:
            raise ActRefused(describe.conflicts_with_main(clash))
        if unknown:
            out.append(describe.fit_unknown(unknown))
        elif closing.main_moved(app.session, mine):
            out.append(describe.MERGE_AGAIN)
        out += describe.decision_facts(followed.of_plan(app.session, mine))
    if not w["ahead"]:
        raise ActRefused(f"{w['branch']} has nothing to merge: it's no commits ahead of your checkout")
    return out


def _d_drop(a: dict[str, Any], app: "App") -> str:
    w = _worktree(app, a["slug"])
    lost = " Its unmerged work is thrown away." if w["needs_force"] else ""
    if w["run"] and not w["task"]:
        return f"Discard the work of plan {w['run']['plan']}: its branch {w['branch']} and every copy its tasks left.{lost}"
    return f"Remove the worktree {w['slug']} ({w['path']}) and delete its branch {w['branch']}.{lost}"


def _f_drop(a: dict[str, Any], app: "App") -> list[str]:
    w = _worktree(app, a["slug"])
    return [f"Branch: {w['branch']}", f"Commits not merged into your checkout: {w['ahead']}",
            "Uncommitted changes: " + ("yes" if w["dirty"] else "none"),
            "Merged: " + ("yes, safe to remove" if not w["needs_force"] else "no"),
            *([describe.copy_line(c) for c in _copies(app, planruns.for_worktree(app.session.active, a["slug"])) if c.slug != w["slug"]]
              if w["run"] and not w["task"] else [])]


def _c_drop(a: dict[str, Any], app: "App") -> dict[str, Any] | None:
    w = _worktree(app, a["slug"])
    if not w["needs_force"]:
        return None
    return {"kind": "typed", "branch": w["branch"],
            "label": f"{w['branch']} has work that isn't merged: type the branch name to drop it"}


def _d_run(a: dict[str, Any], app: "App") -> str:
    rec, fields, run = _run_state(app, a["plan"])
    pv = _plan_view(rec)
    verb = "Resume the run of" if run is not None else "Run"
    return (f"{verb} plan {pv.slug} v{pv.version}: DeepSeek works its {len(fields)} task"
            f"{'s' if len(fields) != 1 else ''}, several at once where they can be, on agent/plan-{pv.slug}-v{pv.version}, spending real money.")


def _asked_item(ident: str) -> "items.Item | None":
    """What agents asked that waits for Mohamed (commit 19): the item, by its id or a question's in it."""
    if messages.exists(ident):
        ident = messages.get(ident).item or ""
    return items.get(ident) if items.exists(ident) else None


def _f_answer(a: dict[str, Any], app: "App") -> list[str]:
    if (i := _asked_item(a["id"])) is not None:
        return [describe.question_fact(m.asker, m.task, m.text) for m in messages.in_item(i.id)]
    return proposal_diff(_proposal(a["id"]).id).splitlines()[:40]


def _bind_answer(a: dict[str, Any], app: "App") -> Any:
    if (i := _asked_item(a["id"])) is not None:
        return {"item": i.id, "status": i.status, "questions": [(m.id, m.status) for m in messages.in_item(i.id)]}
    return _bind_proposal(a, app)


def _d_answer(a: dict[str, Any], app: "App") -> str:
    if (i := _asked_item(a["id"])) is not None:
        if not i.open or i.project != app.session.active:
            raise ActRefused(f"{a['id']} isn't waiting for an answer")
        return (f"Answer what the agents asked with \"{a['answer']}\": this writes an accepted decision (source: you), and it "
                "goes to every agent that asked.")
    return (f"Answer the question {a['id']} with \"{a['answer']}\": this writes an accepted decision (source: you) "
            "and marks the question answered, in one commit.")


def _d_promote(a: dict[str, Any], app: "App") -> str:
    where = f" into {a['folder']}/" if a.get("folder") else " into the folder its type maps to"
    return f"Accept the inbox draft {a['note']}{where} as status: accepted, in one commit."


def _d_add(a: dict[str, Any], app: "App") -> str:
    return (f"Convert {a['path']} to markdown and commit it to {app.session.active}'s sources/ as a source note. "
            "Agents can read it, and anything they read is sent to DeepSeek.")


def _f_add(a: dict[str, Any], app: "App") -> list[str]:
    b = _bind_file(a, app)
    if b["sha"] is None:
        raise ActRefused(f"{a['path']} can't be read")
    return [f"File: {b['path']} ({b['bytes']:,} bytes, sha256 {b['sha'][:12]})"]


def _d_new(a: dict[str, Any], app: "App") -> str:
    return (f"Create a new project {a['name']}: copy the vault template into {a['repo']}/vault/, commit it there, "
            "and register the project.")


def _d_wt_new(a: dict[str, Any], app: "App") -> str:
    return (f"Create a git worktree for agents on a new branch agent/{a['slug']}, from {app.session.active}'s "
            "HEAD.")


def _goal_budget(app: "App", note: str) -> float | None:
    from daedalus.core import tools

    try:
        m = tools.resolve_ref(app.session, note)
        fm = plans._fm_of((app.session.vault_root(m.vault) / m.rel_path).read_text("utf-8"))
        return float(fm.get("budget_usd"))
    except Exception:  # noqa: BLE001
        return None


def _d_goal(a: dict[str, Any], app: "App") -> str:
    return (f"Run the coding loop on the goal {a['note']} in a fresh worktree: DeepSeek edits code there until its "
            "check passes honestly or a cap stops it, spending real money.")


def _f_goal(a: dict[str, Any], app: "App") -> list[str]:
    budget = _goal_budget(app, a["note"])
    if budget is None:
        raise ActRefused(f"{a['note']} isn't a goal note with a budget_usd")
    return [worst_case_line(budget, app, "the goal's budget_usd, spent in full")]


def _fix_errors(a: dict[str, Any], app: "App") -> list[Any]:
    from daedalus.sandbox import runner
    from daedalus.terminal import fixes

    from . import errors

    try:
        looked = errors.look(app.session, app.runner or runner.run)
        found = looked.of(a["agent"])
        fixes.check_can_start(app.session, a["agent"], found, looked.not_checked(a["agent"]))
    except fixes.FixError as e:
        raise ActRefused(str(e)) from None
    return found


def _bind_setup(app: "App") -> list[str]:
    from daedalus.terminal import checkup

    return [f"{i.key} {i.state} {i.text}" for i in checkup.known(app.session).items]


def _d_fix(a: dict[str, Any], app: "App") -> str:
    return describe.fix_heading(a["agent"], len(_fix_errors(a, app)))


def _f_fix(a: dict[str, Any], app: "App") -> list[str]:
    from daedalus.terminal import fixes

    given = fixes.choose(_fix_errors(a, app))
    return [e.text for e in given] + [worst_case_line(fixes.BUDGET_USD, app, "a fix's whole budget")]


def _bind_fix(a: dict[str, Any], app: "App") -> Any:
    from . import errors

    return errors.digest(_fix_errors(a, app))


def _update_of(a: dict[str, Any], app: "App") -> tuple[Any, Any, tuple[str, ...]]:
    from daedalus.terminal import uptodate

    try:
        run = uptodate.find(app.session, a["plan"])
        role, files = uptodate.check_can_start(app.session, run)
    except uptodate.UpdateError as e:
        raise ActRefused(str(e)) from None
    return run, role, files


def _d_update(a: dict[str, Any], app: "App") -> str:
    _, role, files = _update_of(a, app)
    return describe.update_heading(a["plan"], role.name, files)


def _f_update(a: dict[str, Any], app: "App") -> list[str]:
    from daedalus.terminal import uptodate

    _, role, files = _update_of(a, app)
    return [describe.conflicts_with_main(files), describe.update_note(role.name, uptodate.TRIES, uptodate.BUDGET_USD),
            worst_case_line(uptodate.BUDGET_USD, app, "its whole budget")]


def _bind_update(a: dict[str, Any], app: "App") -> Any:
    from daedalus.terminal import uptodate

    run, _, _ = _update_of(a, app)
    return uptodate.heads(app.session, run)


def _d_goal_resume(a: dict[str, Any], app: "App") -> str:
    g = f" with the guidance \"{a['guidance']}\"" if a.get("guidance") else ""
    return f"Resume the latest paused or stopped goal run{g}, spending real money."


def _f_goal_resume(a: dict[str, Any], app: "App") -> list[str]:
    from daedalus.terminal import loop as goal_loop

    runs = goal_loop.all_runs(app.session.active)
    if not runs:
        raise ActRefused(f"there's no goal run in {app.session.active} to resume")
    s = runs[-1]
    budget = float(s.get("budget_usd") or 0)
    return [f"Run {s['run_id']} on {s['goal_ref']}: {s['status']}", worst_case_line(budget, app, "one more batch, "
                                                                                    "its budget_usd in full")]


def _bind_goal_runs(a: dict[str, Any], app: "App") -> Any:
    from daedalus.terminal import loop as goal_loop

    return [(s["run_id"], s["status"], len(s.get("iterations") or [])) for s in goal_loop.all_runs(app.session.active)]


def _plain(text: str) -> Callable[[dict[str, Any], "App"], str]:
    return lambda a, app: text.format(**a, project=app.session.active)


# The acts ----------------------------------------------------------------------------------------------

def _q(value: str) -> str:
    return shlex.quote(value)


ACTS: dict[str, Act] = {}


def _act(a: Act) -> None:
    if a.name in ACTS or a.tier not in TIERS:
        raise ValueError(f"act {a.name}: duplicate, or tier {a.tier!r} isn't one of {TIERS}")
    ACTS[a.name] = a


# Free: reading and Daedalus's own view state
_act(Act("list_projects", ("/vaults",), "free", "List the registered projects (active, pulled).", _obj(),
         lambda a: "/vaults", _plain("List the registered projects.")))
_act(Act("switch_project", ("/vault",), "free",
         "Make another project active. Your conversation starts fresh after this turn.",
         _obj({"name": _NAME}, ("name",)), lambda a: f"/vault {a['name']}", _plain("Switch to the project {name}.")))
_act(Act("pull_project", ("/pull",), "free", "Read another project too (read-only).", _obj({"name": _NAME}, ("name",)),
         lambda a: f"/pull {a['name']}", _plain("Read the project {name} too, read-only.")))
_act(Act("drop_project", ("/drop",), "free", "Stop reading a pulled project.", _obj({"name": _NAME}, ("name",)),
         lambda a: f"/drop {a['name']}", _plain("Stop reading the project {name}.")))
_act(Act("open_note", ("/open",), "free", "Show a note in Obsidian on Mohamed's screen.",
         _obj({"note": _LINE}, ("note",)), lambda a: f"/open {a['note']}", _plain("Open {note} in Obsidian.")))
_act(Act("lint", ("/lint",), "free", "Lint the vaults and their code links (read-only).",
         _obj({"all": {"type": "boolean"}}), lambda a: "/lint" + (" --all" if a.get("all") else ""),
         _plain("Lint {project}'s vault, the shared vault and the code links.")))
_act(Act("project_needs", ("/checkup",), "free", "What a plan will need from this project, whether it's there, and what to do about what isn't.",
         _obj(), lambda a: "/checkup", _plain("Check what a plan needs from {project}.")))
_act(Act("setup", ("/setup",), "card", "Put one part of the project's setup right and commit it: lock (make or update uv.lock) or "
         "commands (make daedalus.toml, which says what agents may run).",
         _obj({"what": {"type": "string", "enum": ["lock", "commands"]}}, ("what",)), lambda a: f"/setup {a['what']}",
         lambda a, app: describe.SETUP_HEADINGS[a["what"]].format(project=app.session.active),
         lambda a, app: [describe.SETUP_FACTS[a["what"]]], lambda a, app: _bind_setup(app)))
_act(Act("cost", ("/cost",), "free", "This session's and today's calls, tokens and dollars, and the caps.", _obj(),
         lambda a: "/cost", _plain("Show what this session and today cost.")))
_act(Act("pending", ("/pending",), "free", "Proposals waiting for Mohamed.", _obj(), lambda a: "/pending",
         _plain("List the proposals waiting.")))
_act(Act("plans", ("/plans",), "free", "Claude's plans: pending (with versions), approved (with run status), rejected.",
         _obj(), lambda a: "/plans", _plain("List the plans.")))
_act(Act("show_proposal", ("/diff",), "free", "What a proposal would change; a plan: its decisions, then its tasks.",
         _obj({"id": _ID}, ("id",)), lambda a: f"/diff {a['id']}", _plain("Show proposal {id}.")))
_act(Act("runs", ("/runs",), "free", "How a plan run went: each task's status, iterations, cost, checks, stop.",
         _obj({"plan": _PLAN}), lambda a: "/runs" + (f" {a['plan']}" if a.get("plan") else ""),
         _plain("Show how the plan run went.")))
_act(Act("wt_list", ("/wt",), "free", "The worktrees: branch, commits ahead, uncommitted changes.", _obj(),
         lambda a: "/wt list", _plain("List the worktrees.")))
_act(Act("wt_diff", ("/wt",), "free", "What a worktree's branch changes, against its merge base.",
         _obj({"slug": _SLUG}, ("slug",)), lambda a: f"/wt diff {a['slug']}", _plain("Show what agent/{slug} changes.")))
_act(Act("goal_list", ("/goal",), "free", "Goal runs and their state.", _obj(), lambda a: "/goal list",
         _plain("List the goal runs.")))
# The context set: reversible (Mohamed gets an Undo in the chat), and it only shapes what Claude reads first.
_act(Act("context_show", ("/context",), "free", "Claude's context set: each entry, its size, ≈ tokens, the total.",
         _obj(), lambda a: "/context", _plain("Show {project}'s context set.")))
_act(Act("context_add", ("/context",), "free", "Add notes or code paths to Claude's context set (Mohamed sees it on the graph).",
         _obj({"entries": _ENTRIES, "with_code": {"type": "boolean"}}, ("entries",)),
         lambda a: "/context add " + shlex.join(a["entries"]) + (" --with-code" if a.get("with_code") else ""),
         lambda a, app: f"Add {', '.join(a['entries'])} to {app.session.active}'s context set."))
_act(Act("context_rm", ("/context",), "free", "Take entries out of Claude's context set (Mohamed sees it on the graph).",
         _obj({"entries": _ENTRIES}, ("entries",)), lambda a: "/context rm " + shlex.join(a["entries"]),
         lambda a, app: f"Take {', '.join(a['entries'])} out of {app.session.active}'s context set."))
_act(Act("context_clear", ("/context",), "free", "Empty Claude's context set (Mohamed sees it on the graph).", _obj(),
         lambda a: "/context clear", _plain("Empty {project}'s context set.")))
_act(Act("context_use", ("/context",), "free", "Make a saved set the active one (Mohamed sees it on the graph).",
         _obj({"name": _NAME}, ("name",)), lambda a: f"/context use {a['name']}",
         _plain("Load the saved set {name} as {project}'s context set.")))
_act(Act("context_save", ("/context",), "free", "Save the active set under a new name (never replaces one).",
         _obj({"name": _NAME}, ("name",)), lambda a: f"/context save {a['name']}",
         _plain("Save {project}'s context set as {name}.")))
_act(Act("context_list", ("/context",), "free", "The saved context sets.", _obj(), lambda a: "/context list",
         _plain("List the saved context sets.")))
_act(Act("context_log", ("/context",), "free", "What Claude read in its latest read window, with reasons.", _obj(),
         lambda a: "/context log", _plain("Show what Claude read lately.")))

# Card: only Mohamed's click completes these
_act(Act("apply_proposal", ("/approve",), "card",
         "Apply a pending proposal (a note, an edit, a lesson) and commit it. Not for plans.",
         _obj({"id": _ID}, ("id",)), lambda a: f"/approve {a['id']}", _d_apply, _f_apply, _bind_proposal))
_act(Act("approve_plan", ("/approve",), "card",
         "Approve a pending plan: writes it and makes its new decisions precedent. Mohamed ticks to accept them.",
         _obj({"id": _ID}, ("id",)), lambda a: f"/approve {a['id']}", _d_approve_plan, _f_approve_plan, _bind_plan,
         _c_approve_plan, panel="approve"))
_act(Act("reject_proposal", ("/reject",), "card", "Reject a pending proposal (not a plan) with a reason.",
         _obj({"id": _ID, "reason": _LINE}, ("id", "reason")), lambda a: f"/reject {a['id']} {a['reason']}",
         _d_reject, lambda a, app: [f"It stays in the queue as rejected: {a['reason']}"], _bind_proposal))
_act(Act("reject_plan", ("/reject",), "card", "Reject a pending plan with a reason Claude reads to revise it.",
         _obj({"id": _ID, "reason": _LINE}, ("id", "reason")), lambda a: f"/reject {a['id']} {a['reason']}",
         _d_reject, lambda a, app: [f"Claude reads the reason with plan_status: {a['reason']}"], _bind_plan,
         panel="reject"))
_act(Act("run_plan", ("/run",), "card",
         "Run an approved plan's tasks, or resume its stopped run. Spends money: the card shows the worst case.",
         _obj({"plan": _PLAN}, ("plan",)), lambda a: f"/run {a['plan']}", _d_run, _run_facts, _bind_run,
         panel="run", live=True))
_act(Act("wt_merge", ("/wt",), "card", "Merge a worktree's branch into Mohamed's checkout (--no-ff).",
         _obj({"slug": _SLUG}, ("slug",)), lambda a: f"/wt merge {a['slug']}", _d_merge, _f_merge, _bind_worktree,
         panel="wt_merge"))
_act(Act("wt_drop", ("/wt",), "card",
         "Remove a worktree and its branch. Unmerged work needs Mohamed to type the branch name.",
         _obj({"slug": _SLUG}, ("slug",)), lambda a: f"/wt drop {a['slug']}", _d_drop, _f_drop, _bind_worktree,
         _c_drop, panel="wt_drop"))
_act(Act("wt_new", ("/wt",), "card", "Create a worktree and branch agent/<slug> for agents.",
         _obj({"slug": _SLUG}, ("slug",)), lambda a: f"/wt new {a['slug']}", _d_wt_new,
         lambda a, app: [f"From {app.session.active}'s HEAD, "
                         f"{_git(app.session.active_repo, 'rev-parse', '--short', 'HEAD')}."],
         lambda a, app: {"head": _git(app.session.active_repo, "rev-parse", "HEAD"),
                         "taken": sorted(worktree.records(app.session.active))}))
_act(Act("answer_question", ("/answer",), "card",
         "Answer a design question, or an item of agents' questions that waits for Mohamed: an option's number, or his own "
         "words. Writes an accepted decision.",
         _obj({"id": _ID, "answer": _LINE}, ("id", "answer")),
         lambda a: f"/answer {a['id']} " + (a["answer"] if a["answer"].isdigit() else _q(a["answer"])),
         _d_answer, _f_answer, _bind_answer))
_act(Act("promote_draft", ("/promote",), "card", "Accept an inbox draft into the folder its type maps to.",
         _obj({"note": _LINE, "folder": _NAME}, ("note",)),
         lambda a: f"/promote {_q(a['note'])}" + (f" {a['folder']}" if a.get("folder") else ""), _d_promote,
         lambda a, app: [], _bind_note("note")))
_act(Act("add_source", ("/add", "/upload"), "card",
         "Convert a local document into the vault's sources/ and commit it.",
         _obj({"path": _LINE}, ("path",)), lambda a: f"/add {_q(a['path'])}", _d_add, _f_add, _bind_file))
_act(Act("new_project", ("/new",), "card", "Create a project vault in a git repo and register it.",
         _obj({"name": _NAME, "repo": _LINE}, ("name", "repo")),
         lambda a: f"/new {a['name']} --repo {_q(a['repo'])}", _d_new,
         lambda a, app: [f"Repo: {a['repo']}"],
         lambda a, app: {"projects": sorted(app.session.registry.projects), "repo": a["repo"]}))
_act(Act("goal_run", ("/goal",), "card", "Have an agent (backend, if you don't say) work on a goal note Mohamed wrote. "
         "Spends money.",
         _obj({"note": _NOTE, "agent": _SLUG}, ("note",)),
         lambda a: f"/goal {a['note']}" + (f" {a['agent']}" if a.get("agent") else ""), _d_goal, _f_goal, _bind_note("note"),
         live=True))
_act(Act("fix", ("/fix",), "card", "Have an agent fix the lint errors in the files it owns and the notes it wrote. Spends at most "
         "$0.05.", _obj({"agent": _SLUG}, ("agent",)), lambda a: f"/fix {a['agent']}", _d_fix, _f_fix, _bind_fix, live=True))
_act(Act("bring_up_to_date", ("/update",), "card", "Have an agent settle a finished plan's conflicts with main, in a copy. main doesn't change: "
         "Mohamed merges the plan afterwards. Spends at most $0.05.", _obj({"plan": _PLAN}, ("plan",)), lambda a: f"/update {a['plan']}",
         _d_update, _f_update, _bind_update, live=True))
_act(Act("goal_resume", ("/goal",), "card", "Resume the latest paused or stopped goal run. Spends money.",
         _obj({"guidance": _LINE}), lambda a: "/goal resume" + (f" {a['guidance']}" if a.get("guidance") else ""),
         _d_goal_resume, _f_goal_resume,
         _bind_goal_runs, live=True))

# The session and its modes: every one ends or replaces this conversation, or walks Mohamed through prompts.
_act(Act("help", ("/help",), "free", "What Daedalus can do (Mohamed's command list).", _obj(), lambda a: "/help",
         _plain("Show Daedalus's command list.")))
_act(Act("attach_open_note", ("/here",), "free",
         "Attach the note open in Obsidian to Mohamed's next message.", _obj(), lambda a: "/here",
         _plain("Attach the note open in Obsidian to the next message.")))
_act(Act("end_session", ("/end",), "card",
         "End the session: propose its CONTEXT.md log entry, walk Mohamed through the proposals, then stop.",
         _obj(), lambda a: "/end",
         _plain("End this session: propose {project}'s log entry and any lessons, walk you through each proposal "
                "(approve, reject, or skip), then stop the server."),
         lambda a, app: ["You answer every proposal yourself, one at a time; nothing is approved without you."],
         lambda a, app: {"proposals": list(app.agent.proposals), "carried": list(app.carried_proposals)},
         live=True))
_act(Act("quit", ("/quit", "/exit"), "card", "Stop the session without a log entry or a review.", _obj(),
         lambda a: "/quit", _plain("Stop the session now, without a log entry or a review of its proposals."),
         lambda a, app: [f"Proposals left pending: {len(app.agent.proposals) + len(app.carried_proposals)}."],
         lambda a, app: {"proposals": list(app.agent.proposals)}))
_act(Act("code_start", ("/code",), "card", "Enter coder mode in a worktree, with an agent (backend, if you "
         "don't say): a fresh coding conversation.",
         _obj({"slug": _SLUG, "agent": _SLUG}, ("slug",)),
         lambda a: f"/code {a['slug']}" + (f" {a['agent']}" if a.get("agent") else ""),
         _plain("Enter coder mode in the worktree {slug}: this conversation ends, and a coding agent that edits "
                "files on agent/{slug} takes Mohamed's next messages."),
         bind=lambda a, app: {"coding": None if app.coding is None else app.coding.slug,
                              "worktrees": sorted(worktree.records(app.session.active))}, live=True))
_act(Act("code_off", ("/code",), "card", "Leave coder mode (Mohamed is offered a commit of the changes).", _obj(),
         lambda a: "/code off",
         _plain("Leave coder mode: you're offered a commit of the worktree's changes, then a fresh chat."),
         bind=lambda a, app: {"coding": None if app.coding is None else app.coding.slug}, live=True))
_act(Act("review_lessons", ("/review",), "card", "Walk Mohamed through the lessons waiting in the shared inbox.",
         _obj(), lambda a: "/review lessons",
         _plain("Walk you through the lessons waiting in the shared inbox: approve, reject, or skip each."),
         bind=lambda a, app: [p.id for p in queue.select("pending", SHARED_NAME)], live=True))

# Controls that never become an act, whatever a note or the playbook says (tests check none is reachable).
NEVER_CONTROLS = ("answering a check-in", "the acceptance tick", "typing a branch name to force a drop",
                  "confirming a card")


# ★ Commands with no act on purpose (commit 18b): roles are Mohamed's, so DeepSeek can't even prepare a card for one.
MOHAMEDS = ("/agent", "/owns", "/change", "/correct", "/claude", "/undo", "/checked", "/takeback", "/plan", "/planning")


def uncovered(registry: dict | None = None) -> list[str]:
    """★ Commands in the registry with no act: each needs a tier, an argument schema and a describe. A new command
    without them fails the registry walk (tests/web/test_cards.py)."""
    covered = {c for a in ACTS.values() for c in a.commands} | set(MOHAMEDS)
    return [n for n in commands.names(registry) if n not in covered]


def card_acts() -> list[str]:
    return [n for n, a in ACTS.items() if a.tier == "card"]


# The tool DeepSeek gets ---------------------------------------------------------------------------------

def _schema_line(a: Act) -> str:
    props = a.schema.get("properties", {})
    if not props:
        return "{}"
    req = set(a.schema.get("required", []))
    parts = []
    for k, spec in props.items():
        kind = spec.get("type", "string")
        if kind == "array":
            kind = "list of strings"
        parts.append(f"{k}: {kind}{'' if k in req else ' (optional)'}")
    return "{" + ", ".join(parts) + "}"


def description() -> str:
    """★ act's description, generated from ACTS: never a hand-written list."""
    free = [a for a in ACTS.values() if a.tier == "free"]
    card = [a for a in ACTS.values() if a.tier == "card"]
    lines = [
        "Do what Mohamed asks, in plain language, through one command and its arguments.",
        "Free commands run at once and return their output to you. Card commands don't run: they put an action "
        "card in the chat, written by the server from the real command, and end your turn; only Mohamed's click "
        "completes one, and you get the result on your next turn. One card per turn. Say what the card will do "
        "before you call it.",
        "Free commands:",
        *(f"- {a.name} {_schema_line(a)}: {a.summary}" for a in free),
        "Card commands (Mohamed clicks):",
        *(f"- {a.name} {_schema_line(a)}: {a.summary}" for a in card),
        "note (optional): one or two sentences shown under the card as what you say; the card's own heading is the "
        "server's.",
    ]
    return "\n".join(lines)


def tool_spec() -> dict[str, Any]:
    return {"type": "function", "function": {
        "name": "act", "description": description(),
        "parameters": {"type": "object", "properties": {
            "command": {"type": "string", "enum": list(ACTS), "description": "one of the commands listed above"},
            "args": {"type": "object", "description": "the command's arguments, as listed"},
            "note": {"type": "string", "description": "optional: what you'd say under a card, briefly"},
        }, "required": ["command", "args"], "additionalProperties": False}}}


# Running an act -----------------------------------------------------------------------------------------

class _Capture:
    """A front end that records what a free act shows, as plain text, and declines every prompt: a free act never
    asks Mohamed anything (a command that would is declined, which is always the safe answer)."""

    def __init__(self, ui) -> None:
        self.ui = ui
        self.lines: list[str] = []
        self.failed = False

    def emit(self, event) -> None:
        text = frontend.plain_text(event)
        if text:
            self.lines.append(text)
        # ★ Commit 16e: only a refusal is a failure. dispatch shows every one as a red "error: …" line (or an
        # unknown command); red text in an answer, like lint's errors, is bad news, not a failed act.
        if isinstance(event, frontend.Say) and (
                ("red" in event.style.split() and text.startswith("error: ")) or text.startswith("unknown command ")):
            self.failed = True

    def confirm(self, prompt: str, choices: tuple[str, ...] = (), panel: str = "") -> str:
        raise EOFError("a free act can't ask anything")

    parallel = False

    def stream(self, task: str = ""):
        from daedalus.terminal.agent import Events

        return Events()


def run_free(app: "App", act: Act, args: dict[str, Any], registry: dict | None = None) -> tuple[bool, str]:
    """Run a free act through the one registry, its output captured for DeepSeek."""
    cap = _Capture(app.ui)
    with app.showing_on(cap):  # this thread only: agents at work beside it still show what they do
        commands.dispatch(app, act.line(args), registry)
    text = "\n".join(cap.lines).strip()
    if len(text) > OUTPUT_MAX:
        text = text[:OUTPUT_MAX] + f"\n[cut: {len(text):,} characters; ask for less]"
    return not cap.failed, text or "(done; nothing to show)"


@dataclass
class Card:
    id: str
    act: str
    args: dict[str, Any]
    heading: str
    facts: list[str]
    note: str
    control: dict[str, Any] | None
    bound: str  # card_hash at creation
    project: str
    created: float  # the server's clock
    status: str = "open"  # open, done, failed, cancelled, rejected, expired, stale
    rejects: bool = False  # commit 16e: a drafted change's card, where Cancel rejects the proposal
    badge: str = ""  # commit 16f: "precedent" on an edit to a decision

    def view(self) -> dict[str, Any]:
        return {"id": self.id, "act": self.act, "heading": self.heading, "facts": list(self.facts),
                "note": self.note, "control": self.control, "badge": self.badge}


def prepare_card(app: "App", act: Act, args: dict[str, Any], note: str, card_id: str, now: float,
                 rejects: bool = False) -> Card:
    """The card for a card act: the server's heading and facts, the control it needs, and its binding. Raises
    ActRefused when the act can't be taken now (nothing to merge, not pending, ...): DeepSeek gets why."""
    try:
        heading = act.describe(args, app)
        facts = [str(f) for f in act.facts(args, app)]
        control = act.control(args, app)
        bound = card_hash(act, args, app)
        badge = card_badge(act, args)
    except ActRefused:
        raise
    except (queue.ProposalError, plans.PlanError, worktree.WorktreeError, context.ContextError, KeyError,
            ValueError, OSError) as e:
        raise ActRefused(str(e)) from None
    note = " ".join((note or "").split())[:NOTE_MAX]
    return Card(card_id, act.name, dict(args), heading, facts, note, control, bound, app.session.active, now,
                rejects=rejects, badge=badge)


def card_badge(act: Act, args: dict[str, Any]) -> str:
    """★ The precedent badge (commit 16f): applying an edit to a decision changes the record future plans cite.
    No tick: nothing new is accepted. The badge only tells Mohamed what he's changing."""
    if act.name == "apply_proposal" and _edits_precedent(_proposal(args["id"])):
        return describe.PRECEDENT_BADGE
    return ""


# A drafted change's card (commit 16e) ------------------------------------------------------------------

AUTO_CARDS = 3  # drafts in one turn that get their own card; past that, one card says how many more wait
REJECT_REASON_MAX = 300
NO_REASON = "Mohamed rejected it from its card without giving a reason."


def draft_act(change_id: str) -> Act:
    """The card a drafted change gets: apply_proposal's, or approve_plan's (with its tick) for a plan."""
    return ACTS["approve_plan" if is_plan_proposal(_proposal(change_id)) else "apply_proposal"]


def reject_reason(text: str) -> str:
    """Cancel's optional reason, as one line; none given is said so."""
    line = " ".join((text or "").split())[:REJECT_REASON_MAX]
    return line or NO_REASON


def still_bound(card: Card, app: "App") -> bool:
    """★ The click re-checks what the card was made from: same project, same objects, same state."""
    if card.project != app.session.active:
        return False
    try:
        return card_hash(ACTS[card.act], card.args, app) == card.bound
    except (ActRefused, queue.ProposalError, plans.PlanError, worktree.WorktreeError, KeyError, ValueError,
            OSError):
        return False


def expired(card: Card, now: float) -> bool:
    return now - card.created >= CARD_TTL_S


STALE = "this changed since DeepSeek suggested it — ask again"


def utc_stamp() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%H:%M UTC")


__all__ = ["ACTS", "MOHAMEDS", "NEVER_CONTROLS", "Act", "ActRefused", "Card", "TIERS", "CARD_TTL_S", "STALE",
           "check_args", "card_hash", "description", "tool_spec", "run_free", "prepare_card", "still_bound",
           "expired", "card_acts", "uncovered", "room", "worst_case_line"]


# What DeepSeek reads in the browser (commit 16e) --------------------------------------------------------------

def _command_re() -> "re.Pattern[str]":
    names = sorted(commands.names(), key=len, reverse=True)
    # a command, and its first word when that word picks a subcommand (/wt new, /context add)
    return re.compile(r"(?<![\w/.:<>~-])(" + "|".join(re.escape(c) for c in names) + r")(?![\w-])(?: ([a-z]+)\b)?")


def _subcommands() -> dict[str, set[str]]:
    """Each command's subcommand words, from the help text Mohamed reads (``/wt new``, ``/context undo``)."""
    out: dict[str, set[str]] = {}
    for m in re.finditer(r"^(/[a-z]+) ([a-z]+)\b", commands.HELP, re.M):
        out.setdefault(m.group(1), set()).add(m.group(2))
    return out


def _act_for(command: str, sub: str | None) -> tuple[str, bool]:
    """The act name(s) for a command as it appears in a command's output, and whether its subcommand word was
    used up by the name."""
    stem = command[1:]
    if sub and f"{stem}_{sub}" in ACTS:
        return f"act {stem}_{sub}", True
    names = [a.name for a in ACTS.values() if command in a.commands]
    if sub and sub in _subcommands().get(command, ()):
        return f"Mohamed's {stem} {sub} (not yours)", True  # a subcommand with no act, e.g. the Undo of a pick
    if not names:
        return f"Mohamed's {stem} command (not yours)", False
    if len(names) > 3:
        prefix = os.path.commonprefix(names)
        return (f"act {prefix}*" if prefix.endswith("_") else "act " + " or ".join(names)), False
    return "act " + " or ".join(names), False


def for_deepseek(text: str) -> str:
    """★ A command's output, or a refusal, as DeepSeek gets it in the browser: every slash command becomes the act
    that does the same (``/wt new <slug> makes one`` → ``act wt_new <slug> makes one``). Mohamed talks and DeepSeek
    acts there, so nothing it reads tells anyone to type a command."""

    def swap(m: "re.Match[str]") -> str:
        name, used = _act_for(m.group(1), m.group(2))
        return name if used or m.group(2) is None else f"{name} {m.group(2)}"

    return _command_re().sub(swap, text)
