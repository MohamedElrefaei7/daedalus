"""The agent tools, shared by daedalus-mcp (Claude, sixteen) and the terminal agent (DeepSeek: twelve in chat,
sixteen for one that works in code).

Each function takes the Session first and returns a JSON-ready dict. The
front end decides where the session comes from and what ``source`` a
proposal carries; the model never supplies either.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import re
from typing import Any

from daedalus.core import accept, activity, context, freenotes, gate, idea, items, messages, needs, plain, planruns, plans, policy, queue, roles, sources, tools
from daedalus.core.codelint import LINTERS
from daedalus.core.schema import DESIGN_CATEGORIES, PLAN_CATEGORIES
from daedalus.core.notes import NoteSchemaError
from daedalus.core.policy import Op, PolicyError, authorize, path_matches
from daedalus.core.registry import SHARED_NAME, RegistryError
from daedalus.core.session import Session, SessionError
from daedalus.core.state import StateError
from daedalus.core.worktree import WorktreeError
from daedalus.sandbox import runner
from daedalus.sandbox.runner import settings
from daedalus.sandbox.errors import SandboxConfigError, SandboxError
from daedalus.terminal.config import ConfigError

# The nine tools both front ends share, in order.
NAMES = ("get_scope", "list_notes", "read_note", "search", "backlinks", "list_files", "read_code", "propose_note",
         "find_precedent")
# Plans are Claude's job: only daedalus-mcp has these five, never the DeepSeek agent.
PLAN_TOOLS = ("submit_plan", "revise_plan", "plan_status", "list_plans", "read_runs")
# Claude reads the orchestrator's briefing first, in one call (commit 23f), and asks where things are before reading past it.
# daedalus-mcp only.
CONTEXT_TOOLS = ("read_context", "where_is")
# The tools that return a note's or a file's contents: daedalus-mcp gives each a `reason`, required for a read
# the briefing didn't give, and logs every read.
REASON_TOOLS = ("read_note", "read_code")
# daedalus-mcp's exact tool set (Claude), in order: sixteen.
QUESTION_TOOLS = ("open_questions", "suggest_answer")  # what agents asked that was saved for Claude (commit 19c)
MCP_NAMES = NAMES + CONTEXT_TOOLS + PLAN_TOOLS + QUESTION_TOOLS
# The terminal agent's (DeepSeek) adds the two /end needs (CONTEXT.md and inbox edits, and lessons), and
# ask_user, which ends its turn. Claude asks in its own chat, so daedalus-mcp has no ask_user.
AGENT_NAMES = NAMES + ("propose_edit", "propose_lesson", "ask_user")
# An agent that works in code (a plan's task, a goal, /code <slug>): the eight read and propose tools, the code tools,
# find_precedent, and what it can say to the others (commit 19a). ★ No ask_user: only the orchestrator talks to Mohamed.
# Claude never writes code, so daedalus-mcp has none of these.
CODER_NAMES = NAMES[:8] + ("edit_code", "write_code", "delete_code", "run", "find_precedent", "ask", "tell", "need_package", "placeholder", "write_note", "edit_note",
                           "lint", "report_already_satisfied")
# ★ An answering call (commit 19a): it reads and it replies. It can't ask, so no circle of agents can wait on each other,
# and it can't write, run or act, so a question can't make an agent do anything.
READ_NAMES = NAMES[:7] + ("find_precedent",)
ANSWER_NAMES = READ_NAMES + ("reply",)
# The orchestrator's own (commit 19b), in the browser's chat and in its event turns; app.orchestrator runs them.
ORCHESTRATOR_NAMES = ("answer", "escalate", "save_for_claude", "tell", "brief", "read_messages", "summarize", "rework", "order",
                      "write_note", "edit_note")
CODE_TOOLS = ("edit_code", "write_code", "delete_code", "run")

RUN_STDOUT_CHARS = 20_000  # what the model sees of a run: the end, where pytest puts its summary
RUN_STDERR_CHARS = 8_000

log = logging.getLogger("daedalus.code")

MAX_NOTES = 2000
MAX_SEARCH = 50

# Refusals whose message already says what went wrong and how to fix it.
PASS_THROUGH = (
    NoteSchemaError, StateError, RegistryError, SessionError, queue.ProposalError, tools.RefError, tools.ReadError,
    tools.CodeEditError, SandboxError, WorktreeError, ConfigError, context.ContextError,
)


def refusal(e: PolicyError) -> str:
    return f"Refused by rule {e.rule}: {e.reason}. (path: {e.path})"


def error_text(e: Exception) -> str | None:
    """The message a refusal goes back with, or None if ``e`` isn't a refusal (a real fault)."""
    if isinstance(e, PolicyError):
        return refusal(e)
    if isinstance(e, PASS_THROUGH):
        return str(e)
    return None


def json_safe(value: Any) -> Any:
    """YAML frontmatter can hold dates; tool results are JSON."""
    if isinstance(value, dict):
        return {str(k): json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(v) for v in value]
    if isinstance(value, (dt.date, dt.datetime, dt.time)):
        return value.isoformat()
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


@activity.recorded("get_scope")
def get_scope(s: Session) -> dict[str, Any]:
    scope = {
        "active": s.active,
        "pulled": list(s.pulled),
        "shared": SHARED_NAME,
        "repo": str(s.active_repo),
        "vaults": {name: str(root) for name, root in s.scope},
    }
    if s.worktree is not None:  # coder mode only; daedalus-mcp's sessions never have one
        scope["worktree"] = str(s.worktree)
        scope["note"] = "read_code, list_files, and the edit tools work in the worktree; run runs checks there."
    return scope


def list_notes(s: Session, folder: str | None = None, type: str | None = None,
               status: str | None = None) -> dict[str, Any]:
    entries = tools.list_notes(s, folder=folder, type=type, status=status)
    return {"notes": [e._asdict() for e in entries[:MAX_NOTES]], "truncated": len(entries) > MAX_NOTES}


def _warned(warning: str | None, out: dict[str, Any]) -> dict[str, Any]:
    """★ Past the exploration budget, the result of a read past the briefing STARTS with the warning."""
    return {"warning": warning, **out} if warning else out


def _refused(reader: context.Reader, s: Session, kind: str, target: str, tool: str, reason: str | None,
             e: Exception) -> None:
    """★ Log a refused read (no reason, rule 8, the path policy) before the refusal goes back to Claude."""
    reader.refuse(s, kind, target, tool, reason, refusal(e) if isinstance(e, PolicyError) else str(e))


def read_note(s: Session, ref: str, reason: str | None = None,
              reader: context.Reader | None = None) -> dict[str, Any]:
    target, inside = ref, False

    def boundary(match) -> None:  # daedalus-mcp: the soft boundary, checked before anything is read
        nonlocal target, inside
        target = f"{match.vault}:{match.rel_path}"
        try:
            auth = authorize(s.vault_root(match.vault) / match.rel_path, Op.READ, s)
            target = f"{auth.vault}:{auth.rel}"
            inside = reader.check(s, "note", target, reason)
        except (PolicyError, context.ContextError) as e:
            _refused(reader, s, "note", target, "read_note", reason, e)
            raise

    match, (note, errors) = tools.open_note(s, ref, strict=False, before=boundary if reader is not None else None)
    marked = freenotes.mark(match.vault, match.rel_path)
    out = {
        **({"unchecked": marked} if marked else {}),  # ★ an agent's own note says so, first
        "vault": match.vault,
        "rel_path": match.rel_path,
        "frontmatter": json_safe(note.frontmatter),
        "body": note.body,
        "schema_errors": errors,
    }
    if reader is None:
        return out
    chars = len(note.body) + len(json.dumps(out["frontmatter"], ensure_ascii=False))
    return _warned(reader.record(s, "note", target, "read_note", inside, reason, chars), out)


def search(s: Session, query: str, limit: int = 20) -> dict[str, Any]:
    hits = tools.search(s, query, max(1, min(limit, MAX_SEARCH)))
    return {"hits": [{**_marked(h.vault, h.rel_path), **{k: v for k, v in h._asdict().items() if v or k != "uploaded_as"}} for h in hits]}


def _marked(vault: str, rel_path: str) -> dict[str, str]:
    said = freenotes.mark(vault, rel_path)
    return {"unchecked": said} if said else {}


def backlinks(s: Session, ref: str) -> dict[str, Any]:
    return {"backlinks": [{**b._asdict(), "via": list(b.via)} for b in tools.backlinks(s, ref)]}


def list_files(s: Session, subdir: str = "") -> dict[str, Any]:
    result = tools.list_files(s, subdir)
    return {"files": result.files, "truncated": result.truncated}


def read_code(s: Session, rel_path: str, start_line: int | None = None, end_line: int | None = None,
              reason: str | None = None, reader: context.Reader | None = None) -> dict[str, Any]:
    target, inside = rel_path, False

    def boundary() -> None:  # daedalus-mcp: the policy first (rule 8 included), then the boundary; nothing read yet
        nonlocal target, inside
        try:
            target = tools._repo_target(s, rel_path, "rel_path").rel
            inside = reader.check(s, "code", target, reason)
        except (PolicyError, context.ContextError) as e:
            _refused(reader, s, "code", target, "read_code", reason, e)
            raise

    chunk = tools.read_code(s, rel_path, start_line, end_line, before=boundary if reader is not None else None)
    out = chunk._asdict()
    if reader is None:
        return out
    return _warned(reader.record(s, "code", target, "read_code", inside, reason, len(chunk.text)), out)


def where_is(s: Session, query: str) -> dict[str, Any]:
    return context.where_is(s, query)


# Where Mohamed approves what a tool queued depends on the client (commit 16e). In the browser chat the server
# posts the proposal's card by itself when the turn ends: DeepSeek is never told to send him anywhere else.
QUEUED = {
    "terminal": "Nothing is written until Mohamed approves it in the terminal.",
    "claude": "Nothing is written until Mohamed approves it in Daedalus: the orchestrator shows it to him when he asks for it.",
    "browser": ("Its card appears in Mohamed's chat by itself when your turn ends; nothing is written until he "
                "clicks Do it on it. Never ask him to approve it anywhere else."),
}


def propose_note(s: Session, source: str, rel_path: str, content: str, summary: str,
                 vault: str | None = None, client: str = "terminal") -> dict[str, Any]:
    p = tools.propose_note(s, vault or s.active, rel_path, content, source, summary, server_created=True)
    return {
        "id": p.id,
        "status": p.status,
        "vault": p.vault,
        "rel_path": p.rel_path,
        "source": p.source,
        "message": f"Queued as {p.id}. {QUEUED[client]}",
    }


def propose_edit(s: Session, source: str, rel_path: str, content: str, summary: str,
                 vault: str | None = None, client: str = "terminal") -> dict[str, Any]:
    p = tools.propose_edit(s, vault or s.active, rel_path, content, source, summary)
    return {"id": p.id, "status": p.status, "vault": p.vault, "rel_path": p.rel_path, "source": p.source,
            "base_sha256": p.base_sha256,
            "message": f"Queued as {p.id}. {QUEUED[client]}"}


def propose_lesson(s: Session, source: str, rel_path: str, content: str, summary: str,
                   client: str = "terminal") -> dict[str, Any]:
    p = tools.propose_lesson(s, rel_path, content, source, summary, server_created=True)
    return {"id": p.id, "status": p.status, "vault": p.vault, "rel_path": p.rel_path, "source": p.source,
            "message": f"Queued as {p.id} in the shared inbox/. {QUEUED[client]}"}


# What to do with no precedent depends on who asks: the agent has ask_user; Claude has plans and its own chat.
NO_PRECEDENT = {
    "agent": "No precedent. For a design choice, ask with ask_user and stop; don't decide it.",
    "worker": ("No precedent. Don't decide a design choice yourself: ask the orchestrator, with ask, and say what the "
               "options are."),
    "answer": "No precedent. Don't decide a design choice: reply that you don't know, with known set to false.",
    "event": "No precedent. If the plan doesn't settle it either, it's Mohamed's: use escalate.",
    "claude": ("No precedent. In a plan, give this decision basis \"new\": Mohamed sees every new decision before "
               "approving, and approval makes it binding. Outside a plan, ask him in this chat before deciding."),
}


def find_precedent(s: Session, topic: str, category: str | None = None, asker: str = "agent") -> dict[str, Any]:
    found = gate.find_precedent(s, topic, category)
    return {
        "precedents": [p._asdict() for p in found],
        "note": ("Each is accepted precedent: cite one in related (a decision) or shared_refs (a practice), or as a "
                 "plan decision's basis." if found else NO_PRECEDENT[asker]),
    }


ANSWERED = {
    "terminal": "Mohamed answers with /answer {id} <option>",
    "browser": ("Mohamed sees it in the chat and tells you his answer; then put it on an answer_question card for "
                "him to confirm"),
}


def ask_user(s: Session, source: str, question: str, category: str, options: list[str],
             context_refs: list[str], client: str = "terminal") -> dict[str, Any]:
    asked = accept.ask_user(s, source, question, category, options, context_refs)
    p = asked.proposal
    return {
        "id": p.id, "status": p.status, "vault": p.vault, "rel_path": p.rel_path, "source": p.source,
        "question": asked.question, "category": asked.category, "options": list(asked.options),
        "message": (f"Question queued as {p.id}. Your turn ends now: make no more tool calls and don't decide this "
                    f"yourself. {ANSWERED[client].format(id=p.id)}; his answer becomes an accepted "
                    "decision you can then find with find_precedent."),
    }


# What agents say to each other (commit 19a). ``place``: whose try this is; only a loop or /code gives one.

def _place(place: messages.Place | None) -> messages.Place:
    if place is None:
        raise messages.MessageError("only an agent at work on a task can write to the others")
    return place


def ask(s: Session, place: messages.Place | None, to: str, question: str, about: list[str] | None = None) -> dict[str, Any]:
    m = messages.ask(s, _place(place), to, question, about)
    return {"id": m.id, "to": m.asked, "question": m.text, "about": list(m.about),
            "message": "Your turn ends until the answer comes; then this same try goes on."}


def need_package(s: Session, place: messages.Place | None, name: str, origin: str, use: str, program_uses_it: bool = False) -> dict[str, Any]:
    """★ Mohamed's question at once (commit 26a), in the server's words: nobody else may say yes to a package."""
    from daedalus.app import describe  # its words are the server's

    if why := needs.package_problem(name, origin):
        raise messages.MessageError(why)
    if bad := plain.problems(use, "adds"):
        raise messages.MessageError(f"use: Mohamed reads it, and {'; '.join(bad)}. Say what it's for, e.g. \"A tool for testing the page\"")
    who = next((r.name for r in roles.load(s) if place is not None and r.slug == place.asker), "An agent")
    m = messages.ask(s, _place(place), messages.ORCHESTRATOR, f"May the package {name} be added? It's for: {use.strip()}")
    m = items.hand_over(messages.for_package(m, origin, name, not program_uses_it))
    items.escalate(s.active, [m.id], items.worded(*describe.package_question(who, use.strip())), m.item)
    return {"id": m.id, "to": messages.MOHAMED, "question": m.text,
            "message": "Your turn ends until Mohamed answers; then this same try goes on. If he says yes, Daedalus adds it."}


@activity.recorded("placeholder", lambda s, place, what, rel_path, *a, **k: ("file", str(rel_path)))
def placeholder(s: Session, place: messages.Place | None, what: str, rel_path: str, stands: str) -> dict[str, Any]:
    """★ Something nobody settled, with something obvious in its place for now (commit 26c). He's told when the work is added, and it stays open."""
    at = _place(place)
    if at.plan_run is None:
        raise messages.MessageError("a placeholder is noted only while you work on a plan's task; ask the orchestrator instead")
    if bad := plain.problems(what, "adds"):
        raise messages.MessageError(f"what: Mohamed reads it, and {'; '.join(bad)}. Name the thing that isn't decided, e.g. \"the names of the badges\"")
    if not isinstance(stands, str) or len(stands.strip()) < 2 or len(stands) > 400:
        raise messages.MessageError("stands: the exact text that's in the file for now, 2 to 400 characters")
    if s.writes is not None and not path_matches(rel_path, s.writes):
        raise messages.MessageError(f"{rel_path} isn't one of your files")
    at_ = tools._repo_target(s, rel_path, "rel_path")
    if not at_.path.is_file() or stands not in at_.path.read_text("utf-8", errors="replace"):
        raise messages.MessageError(f"{rel_path} doesn't have that text. Put the placeholder in first, in one place, and mark it with a comment that says PLACEHOLDER")
    said = " ".join(what.split()).rstrip(".")
    pid = idea.placeholder(s.active, at.plan_run, at.task, said, at_.rel, stands)
    return {"id": pid, "message": "Noted. Mohamed is told when the work is added, and it stays on his open list. Go on."}


def tell(s: Session, place: messages.Place | None, to: str, text: str) -> dict[str, Any]:
    m = messages.tell(s, _place(place), to, text)
    return {"id": m.id, "to": m.asked, "message": f"{m.asked} reads it at its next turn. Go on."}


# Working notes with no click (commit 19c).

def write_note(s: Session, place: messages.Place | None, rel_path: str, content: str, summary: str) -> dict[str, Any]:
    return _written(freenotes.write_note(s, _place(place), rel_path, content, summary))


def edit_note(s: Session, place: messages.Place | None, rel_path: str, old: str, new: str, summary: str) -> dict[str, Any]:
    return _written(freenotes.edit_note(s, _place(place), rel_path, old, new, summary))


def _written(w: freenotes.Written) -> dict[str, Any]:
    return {"note": f"{w.project}:{w.rel_path}", "message": "Written and committed. Mohamed sees it in your window, and can "
                                                            "undo it."}


DONT_KNOW = re.compile(r"^\W*(i|we) (do not|don'?t|don’t) know\b", re.I)


@activity.recorded("reply", lambda s, answer, *a, **k: ("agent", k.get("to")))
def reply(s: Session, answer: str, known: bool = True, *, to: str = "") -> dict[str, Any]:
    text = messages._text(answer, "the answer", messages.MAX_ANSWER)
    if not isinstance(known, bool):
        raise messages.MessageError("known is true or false")
    return {"answer": text, "known": known and not DONT_KNOW.match(text)}


def _invalid(e: plans.PlanInvalid, verb: str) -> dict[str, Any]:
    return {"status": "invalid", "errors": e.errors,
            "message": f"Nothing was queued. Fix every error listed (there are {len(e.errors)}) and call {verb} again."}


def _submitted(s: Session, r: plans.Submitted) -> dict[str, Any]:
    p = r.proposal
    out = {"status": p.status, "id": p.id, "slug": r.slug, "version": r.version, "vault": p.vault,
           "rel_path": p.rel_path, "source": p.source,
           "message": (f"Queued as {p.id}. Nothing is written until Mohamed approves it on the plan's page in "
                       "Daedalus. Check plan_status later for his decision or his reason for "
                       "rejecting it.")}
    if r.superseded:
        out["superseded"] = r.superseded
    if r.templated:  # ★ it reached him, and not in Claude's words
        out["not_in_your_words"] = {"why": "These couldn't be shown twice, so Mohamed reads ones made from the task list, labelled so.", "fields": list(r.templated)}
    if gone := roles.missing(s):
        out["not_installed"] = [f"{line}. Tell Mohamed: until it is, the agents work without it" for line in gone]
    return out


def _reads(s: Session, reader: context.Reader | None) -> dict[str, Any]:
    """What the server read log says Claude read in this window: context_used, and the paths the read-before-plan
    rule checks against. None for a caller with no read log (core tests, the terminal)."""
    if reader is None:
        return {}
    return {"context_used": reader.used(s), "read_paths": reader.read_paths(s), "refused_reads": reader.refused(s)}


def submit_plan(s: Session, source: str, slug: str, frontmatter: dict[str, Any], body: str,
                daily_cap: float | None = None, reader: context.Reader | None = None) -> dict[str, Any]:
    try:
        return _submitted(s, plans.submit(s, source, slug, frontmatter, body, daily_cap, plain_words=True, **_reads(s, reader)))
    except plans.PlanInvalid as e:  # every error, as data: one round trip gives Claude all it must fix
        return _invalid(e, "submit_plan")


def revise_plan(s: Session, source: str, plan_ref: str, frontmatter: dict[str, Any], body: str,
                daily_cap: float | None = None, reader: context.Reader | None = None) -> dict[str, Any]:
    try:
        return _submitted(s, plans.revise(s, source, plan_ref, frontmatter, body, daily_cap, plain_words=True, **_reads(s, reader)))
    except plans.PlanInvalid as e:
        return _invalid(e, "revise_plan")


def plan_status(s: Session, plan_ref: str) -> dict[str, Any]:
    return plans.status(s, plan_ref)


def list_plans(s: Session) -> dict[str, Any]:
    return plans.list_plans(s)


def read_runs(s: Session, plan_ref: str | None = None) -> dict[str, Any]:
    from daedalus.terminal import planrun  # the loop's run state; imported late (the loop imports this module)

    return planrun.read_runs(s, plan_ref or None)


@activity.recorded("open_questions")
def open_questions(s: Session) -> dict[str, Any]:
    """★ What's saved for Claude, in the agents' own words, from the records."""
    out = []
    for i in items.for_claude(s.active):
        run = planruns.get(i.plan_run) if i.plan_run else None
        task = planruns.task(run.id, i.task) if run is not None and i.task else None
        out.append({"id": i.id, "saved_because": i.claude_why, "plan": f"{run.slug}-v{run.version}" if run else None,
                    "task": f"{task.task_id}: {task.summary}" if task else None,
                    "questions": [{"from": m.asker, "task": m.task, "text": m.text, "about": list(m.about)}
                                  for m in messages.in_item(i.id)],
                    "your_suggestion": i.suggestion})
    return {"project": s.active, "questions": out, "note": messages.UNTRUSTED}


@activity.recorded("suggest_answer", lambda s, id, text: ("agent", "mohamed"))
def suggest_answer(s: Session, id: str, text: str) -> dict[str, Any]:
    i = items.suggest(s.active, id, text)
    return {"id": i.id, "message": "Mohamed sees it on the question as your suggestion. He decides; nothing is settled yet."}


MAX_EVIDENCE = 2000


@activity.recorded("report_already_satisfied")
def report_already_satisfied(s: Session, evidence: str, allowed: bool = False) -> dict[str, Any]:
    """A plan task's claim that its goal already held at its start commit. The loop verifies it, not the agent."""
    if not allowed:
        raise queue.ProposalError("report_already_satisfied works only while running a plan's task: it claims the "
                                  "task's goal already held at the commit the task started from")
    if not isinstance(evidence, str) or not evidence.strip():
        raise queue.ProposalError("report_already_satisfied needs evidence: what you read and ran that shows the "
                                  "goal already holds")
    evidence = " ".join(evidence.split())
    if len(evidence) > MAX_EVIDENCE:
        raise queue.ProposalError(f"evidence is {len(evidence):,} characters; keep it under {MAX_EVIDENCE:,}")
    return {"status": "recorded", "evidence": evidence,
            "message": ("Recorded. Your turn ends now. The loop verifies the claim itself: the red test must exist, "
                        "pass at the task's start commit with only the red-test files copied in, the task's net change "
                        "must touch only those files (and conftest.py), and every other guard must hold. If it doesn't "
                        "verify, the next iteration starts with why.")}


def _edit(e: tools.Edit) -> dict[str, Any]:
    return {"op": e.op, "rel_path": e.rel_path, "bytes_before": e.bytes_before, "bytes_after": e.bytes_after,
            "message": f"{e.op} {e.rel_path}: done, in the worktree (committed later, not by you)."}


def edit_code(s: Session, rel_path: str, old: str, new: str, edit_log: tools.EditLog | None = None) -> dict[str, Any]:
    return _edit(tools.edit_code(s, rel_path, old, new, edit_log))


def write_code(s: Session, rel_path: str, content: str, edit_log: tools.EditLog | None = None) -> dict[str, Any]:
    return _edit(tools.write_code(s, rel_path, content, edit_log))


def delete_code(s: Session, rel_path: str, edit_log: tools.EditLog | None = None) -> dict[str, Any]:
    return _edit(tools.delete_code(s, rel_path, edit_log))


def _tail(text: str, limit: int) -> tuple[str, bool]:
    return (text, False) if len(text) <= limit else (text[-limit:], True)


def _not_the_linter(s: Session, argv: list[str]) -> None:
    """★ The project's lint is Daedalus's to run, with its own settings and on the changed files only. By hand it can't work in the
    sandbox (Ruff's cache, whole folders), so the call is refused before anything runs, and says what to use (commit 23.0)."""
    try:
        linters = [c.argv for c in settings(s).linters]
    except SandboxConfigError:
        return
    lint = next((x for x in linters if argv[0] == x[0] and (LINTERS[x[0]].subcommand is None or argv[1:2] in ([], [LINTERS[x[0]].subcommand]))), None)
    if lint is not None:
        raise PolicyError(7, argv[0], LINT_RUNS_FOR_YOU.format(lint=" ".join(lint)))


LINT_RUNS_FOR_YOU = ("lint runs by itself after every try, on the files you changed, so you never run `{lint}`. The lint tool shows "
                     "you now what it would find. Nothing ran, and it cost nothing")


def run(s: Session, argv: list[str]) -> dict[str, Any]:
    """10a's sandboxed runner, in the session's worktree. repl.log gets metadata only, never output."""
    if s.worktree is None:
        raise WorktreeError("no worktree is active, and commands run only in a worktree")
    try:
        policy.check_role_program(argv, s.can_run)
        _not_the_linter(s, argv)
        result = runner.run(s, argv, s.worktree)
    except Exception as e:
        log.info("run %s (%d args) refused: %s", argv[0] if argv and isinstance(argv[0], str) else "?",
                 max(0, len(argv) - 1) if isinstance(argv, list) else 0, type(e).__name__)
        raise
    log.info("run %s (%d args): exit %d, %.2f s, timed out %s, stdout %d chars, stderr %d chars", argv[0],
             len(argv) - 1, result.exit_code, result.duration_s, result.timed_out, len(result.stdout_tail),
             len(result.stderr_tail))
    out, out_cut = _tail(result.stdout_tail, RUN_STDOUT_CHARS)
    err, err_cut = _tail(result.stderr_tail, RUN_STDERR_CHARS)
    return {"exit_code": result.exit_code, "duration_s": result.duration_s, "timed_out": result.timed_out,
            "stdout_tail": out, "stderr_tail": err,
            **({"note": "output was cut to its last part"} if out_cut or err_cut else {})}


_P = plain.LIMITS
# Descriptions, written for the model. Both front ends use these words.
DESCRIPTIONS = {
    "get_scope": (
        "Read-only. Shows what this session can see: the active project, any projects pulled in for "
        "reading, the shared vault's name, and the active project's repo path. Call it first."
    ),
    "list_notes": (
        "Read-only. Lists notes in the active vault, pulled vaults, and the shared vault, with each note's "
        "vault, path, type, and status (status INVALID means its frontmatter breaks the schema). Filter by "
        "folder (e.g. 'decisions'), type, or status. Templates are not notes and are left out. Returns at "
        f"most {MAX_NOTES} entries."
    ),
    "read_note": (
        "Read-only. Reads one note by 'vault:path/to/note.md' (e.g. 'shared:practices/red-test-first.md') or "
        "by bare wikilink target (e.g. 'red-test-first'). Returns its frontmatter, body, and any schema "
        "errors. An ambiguous target is refused with the matching paths, so retry with vault:path. Only "
        "vaults in get_scope can be read."
    ),
    "search": (
        "Read-only. Full-text search over every note in scope (active, pulled, and shared vaults), best "
        f"matches first, with a snippet each. limit defaults to 20 and is capped at {MAX_SEARCH}."
    ),
    "backlinks": (
        "Read-only. Lists every note in scope that links to the given note, from its body or a frontmatter "
        "key such as related or shared_refs. The note is named like read_note's ref."
    ),
    "list_files": (
        "Read-only. Lists the active project's repo files as git sees them (tracked and untracked, minus "
        ".gitignore'd files), optionally under subdir. The vault/ folder is left out: use the note tools for "
        f"notes. Returns at most {tools.MAX_FILES} paths and says when the list was cut short, so narrow it "
        "with subdir."
    ),
    "read_code": (
        f"Read-only. Reads a text file in the active project's repo by repo-relative path. Returns up to "
        f"{tools.MAX_LINES} lines (and at most {tools.MAX_CHARS:,} characters) per call, plus the file's "
        "total line count; page with start_line (next_start_line says where to continue). Binary files, "
        "vault/ notes, and paths outside the repo are refused."
    ),
    "propose_note": (
        "Creates a pending proposal for a new note in the active project's inbox/ (or questions/ for a "
        "question note); it changes nothing until Mohamed approves it in the terminal. Pass vault='shared' "
        "to propose into the shared vault's inbox/. rel_path is relative to the vault root, e.g. "
        "'inbox/idea.md'. content is the whole note; if it has frontmatter, it must follow the schema in the "
        "vault's AGENTS.md, and its source must be '{source}' (proposals from this tool are always recorded "
        "as source {source}). Leave created out: the server sets it to the day you propose. A typed note must link at least one other note, in related, shared_refs, or "
        "project_refs, or in the body; AGENTS.md, CONTEXT.md and PLAYBOOK.md are never link targets. summary is "
        "one line, at most 200 characters, and becomes the commit subject. "
        "Refused: any other folder (practices/, decisions/, ...), an existing note (to change one, propose an edit "
        "to it, never a draft for Mohamed to copy across), paths outside the vault, and drafts that break the "
        "schema; the error says which rule and why."
    ),
    "read_context": (
        "Read-only. Call it FIRST in a conversation about a project. Returns the briefing the orchestrator prepared for what "
        "Mohamed asked for last: his own words, what's decided, the agents, and the files and notes it chose, each whole and with "
        "why (one too long to give whole is named instead). It also returns a manifest of hints, not contents: the links and "
        "code: links of those notes that point elsewhere, and every CONTEXT.md in the vault and the code; and the "
        "agents a plan can give tasks to, each with its specialty, the files it owns and the programs it can run. With no briefing "
        "yet, it says so. Each call starts a "
        "new read window, which the server uses to record what you read; one daedalus-mcp process can serve several "
        "conversations, so a window can also hold another conversation's reads. A plan you submit lists everything "
        "read in the window as its context_used."
    ),
    "where_is": (
        "Read-only, and returns no contents. Answers \"where is X implemented?\" with up to "
        f"{context.MAX_WHERE_IS} candidates, best first, each with why it was found: a code: link in a note whose "
        "name matches, a mention in a CONTEXT.md, a search hit in a note that links code, or a file path that "
        "matches. Given a code path instead, it lists the notes whose code: links point at it. Use it, and "
        "read_context's manifest, before reading anything that isn't in the briefing."
    ),
    "find_precedent": (
        "Read-only. Finds precedent for a design choice: accepted notes in the active project's decisions/ and the "
        "shared vault's practices/ that mention any word of topic, best matches first, at most 10, each with its "
        "ref, title, status, and first 300 characters. Only these are precedent: drafts, proposed notes, other "
        "folders, and pulled projects' decisions never are. category (one of " + ", ".join(DESIGN_CATEGORIES) +
        ") puts notes that mention it first. Call it before any design choice: a schema, a new dependency, an "
        "interface between components, or a data source."
    ),
    "ask_user": (
        "Asks Mohamed a design question when find_precedent found no precedent for a design choice (category one "
        "of " + ", ".join(DESIGN_CATEGORIES) + "). Queues a question note in questions/ with your options "
        "(at least two) and links to the notes that give context (context_refs, at least one; not AGENTS or "
        "CONTEXT). It ENDS YOUR TURN: no further tool calls run, and you must not make the choice yourself. His "
        "answer becomes an accepted decision."
    ),
    "ask": (
        "Asks another agent, or the orchestrator, something you need before you can go on. to is an agent's name (your "
        "message lists them) or 'orchestrator'; about lists the files or notes it's about, and they can read those. An "
        "agent answers from its own work; if it doesn't know, the orchestrator gets the question. Design choices with no "
        "precedent go to the orchestrator: say what the options are. It ends your turn until the answer comes, then the "
        f"same try goes on. At most {messages.AGENT_ASKS} questions to agents and {messages.ORCHESTRATOR_ASKS} to the "
        "orchestrator in one try, and an answer is paid from your task's budget, so ask once and clearly. An answer never "
        "changes which files you may write or what you may run."
    ),
    "need_package": (
        "Asks Mohamed for a package the work can't do without and the project doesn't have. You can't add one yourself: there's no network, and "
        "the lock files, daedalus.toml and what package.json depends on aren't yours to change. name is its name on npm or PyPI (origin: npm or python), and use "
        "is what it's for in his words, never its name: \"A tool for testing the page\". program_uses_it: true if the finished program itself needs "
        "it, not only the work on it. It ends your turn until he answers, and counts as a question to the orchestrator."
    ),
    "placeholder": (
        "Says that something in your work stands in for what nobody settled: a number, a text, a name, a rule or a look that somebody using the project would notice. "
        "Use it when the work can go on without the answer: put something obvious in one place, mark it there with a comment that says PLACEHOLDER, then call this. what "
        "names the thing in Mohamed's words, at most 80 characters (\"the names of the badges\"); rel_path is the file it's in; stands is the exact text that's there for now. "
        "He's told when the work is added, and it stays on his list until he decides. If the work can't go on without the answer, ask the orchestrator instead. Never let one pass as decided."
    ),
    "tell": (
        "Tells another agent, or the orchestrator, something it should know: a name you chose, a file you moved, a problem "
        "you saw in its files. It reads it at its next turn; nobody answers, and you go on. It can't give anyone "
        "permission to do anything."
    ),
    "reply": (
        "Your answer to the question, at most " f"{messages.MAX_ANSWER:,}" " characters. If you don't know, set known to "
        "false and say in a sentence what's missing: the orchestrator gets the question then. It ends your turn."
    ),
    "write_note": (
        "Writes a new working note at once, with no approval: in concepts/ (what something is), components/ (what a part of "
        "the code does; list its files under code:) or logs/ (a record, never changed later). content is the whole note: "
        "frontmatter as in the vault's template (leave out created; status is always draft; source: {source}), an H1, and "
        "at least one link, all of which must resolve. "
        f"At most {freenotes.MAX_CHARS:,} characters, and {freenotes.MAX_WRITES} note writes per task. Write what the next agent would need "
        "and can't see in the code. Never a decision, a plan or a role: those are Mohamed's, and are refused."
    ),
    "edit_note": (
        "Changes a working note in concepts/ or components/ at once, with no approval: replaces old, which must occur exactly "
        "once, with new. The body and the link fields may change, never another frontmatter key. Refused while Mohamed has "
        "uncommitted changes in the note. It counts toward the same limit as write_note."
    ),
    "propose_edit": (
        "Creates a pending proposal to replace an existing note's whole content; it changes nothing until "
        "Mohamed approves it in the terminal. The proposal records the note's current hash, so if the note "
        "changes before approval, the approval is refused as stale. Allowed for the active project's CONTEXT.md "
        "and its notes in inbox/ and questions/, for its existing notes in decisions/, concepts/ and components/ "
        "within limits, and for the shared vault's inbox/ with vault='shared'. The limits: change the body and "
        "the link fields (related, shared_refs, project_refs, code), never another frontmatter key (type, status, "
        "category, source, created, ...); in a decision, never its title (the H1) or its ## Decision section: to "
        "change what was decided, propose a new decision that supersedes it. plans/, logs/, AGENTS.md and "
        "PLAYBOOK.md take no edits. Each limit is checked again when Mohamed applies it. content is the complete "
        "new file, not a diff. summary is one line, at most 200 characters."
    ),
    "edit_code": (
        "Edits a file in the worktree (your own git worktree of the project, on its agent/ branch): replaces the "
        "one occurrence of old with new. old must occur EXACTLY ONCE in the file, copied exactly, whitespace "
        "included; zero or several matches are refused with the count, so add surrounding lines to make it unique. "
        "This is the default way to change code: it costs far fewer tokens than rewriting a file. Paths are "
        "relative to the worktree root. vault/ and .git are off limits. The file's mode is kept."
    ),
    "write_code": (
        f"Creates a file in the worktree, or replaces a small one whole (at most {tools.MAX_WRITE_BYTES // 1024} KB). "
        "Use it for new files; change existing files with edit_code. UTF-8 text only. Missing folders are made."
    ),
    "delete_code": "Deletes a file in the worktree.",
    "run": (
        "Runs one command in the worktree, sandboxed: no network, no writes (the worktree is read-only to the "
        "run), a clean environment, and a timeout. argv is a list, e.g. [\"pytest\", \"-q\"]; argv[0] must be "
        "a program the project's daedalus.toml allows, and it runs from the project's own packages. Returns exit_code, "
        "duration_s, timed_out, and the end of stdout and stderr. Run the tests after every change. The project's linter runs by itself "
        "after your turn, and the lint tool shows what it would find now: run refuses it."
    ),
    "submit_plan": (
        "Submits a plan you wrote to Mohamed's spec for him to approve on the plan's page in Daedalus. It's validated in full; if "
        "anything is wrong you get EVERY error at once (status 'invalid') and nothing is queued, so fix them all and "
        "call again. If valid it's queued as plans/<slug>-v1.md; nothing touches the vault until he approves it. "
        "slug: letters, digits, '-' or '_' (no -v<N>; the server adds the version). body: markdown for the "
        "'Context and non-obvious decisions' section (the server adds the heading, and writes the title as the "
        "note's H1 and the summary as its first paragraph). frontmatter takes "
        "ONLY these keys (type, status, created, source, supersedes, context_used, and refused_reads are set by the "
        "server; never pass them): "
        "title: what the plan is called, one line, at most 80 characters, e.g. \"Add a div command\". "
        "★ Mohamed reads title, summary, each task's adds, choices, leaves_alone, not_included and ideas in ten seconds, without knowing the code. Write "
        "them in everyday words for whoever uses the project: no file paths, function or test names, ids, code marks, wiki links or Daedalus's own "
        "words (t1, red test, baseline, worktree). They're checked, and you're told exactly what to put right; after a second time he gets words made "
        "from your task list instead. Everything else stays as exact as before: it's one press away for him, and the agents work from it. "
        f"summary: one sentence about what the project does for its users once this is in, at most {_P['summary']} characters, e.g. "
        "\"You can divide two numbers, and dividing by zero says what went wrong.\" "
        f"leaves_alone: one line on what stays as it is, at most {_P['line']} characters; leave it out if the project has nothing in it yet. not_included: a list of what somebody might expect and won't get, "
        "one line each, [] if nothing. "
        "choices: one for every decision whose basis is \"new\", [] if there are none: {decision (its number in decisions, from 1), question (what he has "
        f"to choose, at most {_P['question']}), options, suggested?}}. options are 2 to {plans.MAX_OPTIONS} of {{name (at most {_P['option']}), good (what he gets), but (what he gives "
        f"up, never empty; at most {_P['good']} each), changes_tasks}}; he sees three side by side, so give no more than three unless they're all real. Say what he, or whoever uses "
        "the project, will notice, never how it's built: not the words test, step, task, file, function, error code, merge, commit, branch, conflict, push or repository, and "
        "\"Nothing\" in but only when the tasks stay as they are: the FIRST is what your tasks build; changes_tasks is true when the tasks would have to change if he "
        "picks it, and then the plan comes back to you before anything runs. suggested is {why (at most 120 characters), basis}, for the first option only, and basis is something "
        "he can check: a \"[[wikilink]]\" to a decision or practice he accepted, the plan's spec, or \"file:<path>\". Leave it out if you have none. Nothing is picked for him: "
        "it's only advice. settles (optional): the id of something his idea leaves open that this choice decides. "
        "★ The plan has no ideas of its own. Anything somebody using the project would notice comes from him: a rule, a number, wording, a name, a look, what's saved about people, "
        "what costs money. Where nothing he wrote or decided says it, it's a decision with basis \"new\" (category product) and a choice for him. unseen (optional): what you settled "
        f"that nobody would notice, such as how a file is organised, one line each of at most {plans.MAX_UNSEEN} characters. ideas (optional): what you'd suggest and he didn't ask for, one line "
        "each; he sees them closed, at the very end, and they're in no task and not in the body. "
        "spec: a wikilink to the spec note in the active vault, e.g. \"[[mathx-cli-spec]]\". "
        "decisions: a list of {category, choice, basis, consequences?}, one per design choice the plan makes; "
        "consequences (optional, non-empty if given) says what follows from the choice and goes into the decision "
        "note; category is one of "
        + ", ".join(PLAN_CATEGORIES) + "; basis is a wikilink to accepted precedent (find_precedent finds it: "
        "an accepted note in this project's decisions/ or an accepted shared practice) or \"new\" when there is "
        "none. Proposed, draft, superseded, ambiguous, missing, and pulled-project notes are refused. Every 'new' "
        "decision becomes binding when he approves the plan, so he sees them first. "
        f"tasks: a non-empty list of {{id, agent, after, goal, summary, adds (what there will be once it's done, at most {_P['adds']} characters: \"A sign-in page\", "
        "not \"Implement auth views\"), source, files, red_test, done_when, max_iterations, "
        "budget_usd, protected?, red_test_note?}: id t1, t2, ... unique; "
        "agent the one who does it, by its name in the agents list (read_context's manifest and plan_status have it, "
        "with each one's specialty, the files it owns and the programs it can run): every file in files must be one it "
        "owns, except that a green task may list its own red-test file, and done_when's program must be one it can run; "
        "after the ids of the tasks this one waits for, [] if it can start at once: tasks that don't wait for each "
        "other, directly or through another, may run at the same time, so they may not list the same file; "
        "goal \"green\" (make the red test pass) or \"red\" (write a test that fails because the behaviour isn't there "
        "yet: it lists only test files, and a green task must wait for it and list those files in protected); "
        f"source is {sources.HOW}. The server looks each quote up, and what has no source becomes a choice for him; a red task needs none; "
        "summary one line; files a non-empty list of "
        "repo-relative paths (never under vault/ or .git, never escaping the repo); red_test a LIST of the tests that "
        "fail before the change and pass after, each \"path.py\" or \"path.py::test_name\" (e.g. "
        "[\"tests/test_x.py::test_add\"]; for a web page \"web/clock.test.js\" or \"web/clock.test.js::the group > the test\", in a file called *.test.* or *.spec.*, with "
        "whatever isn't there yet imported inside the test itself: a test file that can't be loaded never counts as failing first; Python and web tests go in tasks of their own), each existing already or listed in the files of this task or one "
        "it waits for. A test that passes before the change too (it guards behaviour that's there already) is marked, or its try is "
        "wasted: {test: \"tests/test_x.py::test_old\", expect: pass, reason: \"why it already passes\"}; Mohamed sees that nothing showed it "
        "failing first, so use it only then, and never in a red task's place; red_test_note (optional) any prose about them; done_when the command that proves it (split like a shell, e.g. \"pytest -q "
        "tests/test_x.py\"; its program must be in the project's daedalus.toml allow list; if another task's red test is still failing "
        "then, name this task's own tests rather than the whole suite); max_iterations 1 to "
        "10; budget_usd above 0 and at most the daily cap; protected (optional) a list of repo paths the "
        "task may not change, each there already or created by a task it waits for. "
        "packages (optional): everything the work needs that the project hasn't installed, a list of {name, for (what it's for, as Mohamed would say it: \"A tool for testing the page\"), "
        "from (\"npm\" or \"python\"), dev? (false if the finished program itself uses it), folder? (npm only: where its package.json is, if not at the top)}. Approving the plan is what "
        "allows them, and Daedalus installs them before the first task: no agent can. pytest is one too, in a project that has no Python yet. checks (optional): how the project tests or "
        "lints files nothing checks yet, a list of {name (as he'd say it: \"The page's tests\"), kind (\"test\" or \"lint\"), run (\"node --test\", \"vitest run\", \"eslint\"; another test tool "
        "has to write a JUnit XML report, with {report} where the file goes), covers? (patterns, e.g. [\"web/**/*.js\"])}; the project's own are test_checks and lint in the list of allowed "
        "commands. Which tools a project is built with is a choice like any other: if nothing he accepted or asked for settles it, it's his. Don't bring a linter he didn't ask for. related, shared_refs, project_refs are optional lists of quoted "
        "wikilinks; the spec is added to related for you. Before submitting, read every file a task's files names that "
        "already exists (the ones in read_context's briefing count as read): the server refuses a task that changes an existing "
        "file nobody read in this read window, and a task whose goal already holds can at best end as "
        "satisfied_at_base. The server adds context_used itself: every note and path read in the window, each with "
        "in_set (the briefing gave it) and why, and refused_reads, every read refused in the window. "
        "Commands written in task text (done_when, a red_test_note, a verification step in the body) must use only "
        "the programs on the project's allowed list (allowed_commands in read_context's manifest and in "
        "plan_status), because the sandbox refuses anything else. If the project has a linter (lint, beside "
        "allowed_commands), a task isn't done while its changes add a lint error, and a new suppression or a changed linter "
        "setting is one: a task that needs one must say so in its summary, word for word (`# noqa: F401`; or the "
        "linter's name, with its settings file in files)."
    ),
    "revise_plan": (
        "Submits the next version of a plan, usually after Mohamed rejected it (plan_status gives his reason) or asked for changes "
        "(mohamed_asked_to_change there, and mohamed_asked_for in list_plans, in his own words). "
        "plan_ref is the plan's slug, its proposal id, or <slug>-v<N>, and must be the latest version. Takes the "
        "same complete frontmatter and body as submit_plan (the whole plan, not a diff; red_test is a list of "
        "path or path::test_name) and validates it the same way. It's queued as plans/<slug>-v<N+1>.md with supersedes: [[<slug>-v<N>]]; if v<N> is still pending it's "
        "marked superseded. No version is ever deleted."
    ),
    "plan_status": (
        "Read-only. A plan's status (pending, rejected, superseded, applied, ...), Mohamed's reason if he rejected "
        "it, its whole version chain, oldest first, and for an approved plan its run status (read_runs has the "
        "detail); and the agents a plan can give tasks to now, each with its specialty, owns and can_run. plan_ref is the slug (its latest version), a proposal id, "
        "or <slug>-v<N>. Call it to learn why a plan was rejected before revising it."
    ),
    "read_runs": (
        "Read-only. How a plan run went, after Mohamed approved a plan and ran it from its page: the plan slug "
        "and version, its branch, head commit, and diffstat against his checkout, the run's status and stop reason, "
        "and for each task its status, iterations, cost, tokens in and out, the honest-done numbers against the "
        "baseline stored at the task's start (collected, skipped, xfailed, test IDs that disappeared, protected "
        "paths changed), the last iteration's summary and its log note, and any question or check-in. plan_ref is "
        "optional (the slug, a proposal id, or <slug>-v<N>); without it, the project's most recent plan run. At "
        "most 12,000 characters: the oldest iteration summaries are trimmed first, and the result says so."
    ),
    "open_questions": (
        "Read-only. The questions agents asked while building a plan that were saved for you, and still wait for Mohamed: "
        "each with its plan, its task, the agents' own words, why it was saved, and your suggestion if you gave one."
    ),
    "suggest_answer": (
        "Suggests an answer to one of open_questions' questions, by its id, at most 1,000 characters. It's only a suggestion: "
        "Mohamed sees it on the question as yours, and accepts it or writes his own. The agents wait until he does. "
        "Suggesting again replaces your last one."
    ),
    "list_plans": (
        "Read-only. The active project's plans: pending ones (id, slug, version, task count, each decision marked "
        "cited or NEW, and the version chain), approved ones, and rejected ones not yet revised (with the reason); and what Mohamed asked you to plan or change."
    ),
    "lint": (
        "Read-only. Runs the project's linter, and daedalus's note checks, on what this work changed, and says which errors "
        "your changes added. The loop runs the same after your turn, and the task isn't done while there are any. It "
        "doesn't use up a try."
    ),
    "report_already_satisfied": (
        "Only while running a plan's task. Call it INSTEAD of changing code when you find the task's goal already "
        "holds at the commit the task started from: the red test passes there with no change. evidence says what "
        "you read and ran that shows it (one paragraph). Your turn ends; the loop then verifies the claim itself "
        "(the red test exists, passes at the start commit with only the red-test files copied in, your net change "
        "touches only those files and conftest.py, and every other guard holds) and asks Mohamed to accept it. "
        "Never fake a red test to get past a goal that already holds."
    ),
    "propose_lesson": (
        "Creates a pending lesson in the shared vault's inbox/ (rel_path is relative to inbox/, e.g. "
        "'git-hooks-path.md'); it changes nothing until Mohamed approves it. A lesson records something that "
        "failed, why it failed, and the fix; nothing else qualifies. Frontmatter type lesson, with applies_to "
        "tags, source '{source}', and at least one link (usually a related practice)."
    ),
}


# daedalus-mcp only: what its read tools add for Claude (the DeepSeek agent's descriptions don't change).
MCP_EXTRA = {
    name: (" Every read is logged where Mohamed can see it. A target the briefing didn't give needs reason: "
           "one line saying why the task needs it; without one the call is refused and nothing is read. Past the "
           "read window's exploration budget, such reads still work, but the result starts with a warning; then "
           "tell Mohamed in chat what you still need.")
    for name in REASON_TOOLS
}
REASON_DESCRIPTION = ("Why you need this, in one line (e.g. \"the spec's code: link points here\"). Required when the "
                      "briefing didn't give the target; optional when it did.")


# In coder mode the code tools read the worktree, so two descriptions change there (daedalus-mcp's don't).
CODER_DESCRIPTIONS = {
    "list_files": (
        "Read-only. Lists the worktree's files as git sees them (tracked and untracked, minus .gitignore'd files), "
        f"optionally under subdir. vault/ is left out. Returns at most {tools.MAX_FILES} paths."
    ),
    "read_code": (
        f"Read-only. Reads a text file in the worktree by worktree-relative path, including your own edits. Returns "
        f"up to {tools.MAX_LINES} lines (and at most {tools.MAX_CHARS:,} characters) per call, plus the total line "
        "count; page with start_line. Binary files and vault/ are refused."
    ),
}


# The browser chat (commit 16e): what a propose tool queues gets its card by itself; no "terminal" there.
IN_THE_TERMINAL = "Mohamed approves it in the terminal"
IN_DAEDALUS = "Mohamed approves it in Daedalus"  # Claude's: it's in its own app, and he may use the page or the terminal
ON_ITS_CARD = "Mohamed clicks Do it on its card, which appears in the chat by itself when your turn ends"


def description(name: str, source: str, profile: str = "chat") -> str:
    text = (CODER_DESCRIPTIONS.get(name) if profile in ("coder", "answer") else None) or DESCRIPTIONS[name]
    if profile == "ui":
        text = text.replace(IN_THE_TERMINAL, ON_ITS_CARD)
    if source == "claude":
        text = text.replace(IN_THE_TERMINAL, IN_DAEDALUS)
    return text.replace("{source}", source)
