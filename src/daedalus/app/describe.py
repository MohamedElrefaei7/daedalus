"""Every human sentence the panels show (commit 16c).

The page renders strings; it never builds a sentence. Plans, reads, runs, worktrees and lint all go through here,
so one module decides how Daedalus talks to Mohamed about them.

★ What these functions return is plain text. Titles, summaries, reasons, choices and output come from Claude,
DeepSeek, notes and runs, so they're untrusted: the page sets every string with ``textContent``, and nothing here
returns markup.
"""

from __future__ import annotations

import re
import shlex
from typing import Any, Iterable

MAX_LINE = 160  # a collapsed card's summary line


def plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


def one_line(text: Any, limit: int = MAX_LINE) -> str:
    """Whitespace collapsed to single spaces, cut at ``limit`` with an ellipsis."""
    s = " ".join(str(text or "").split())
    return s if len(s) <= limit else s[: limit - 1].rstrip() + "…"


# Commit 16f: an edit to a decision changes the record that future plans cite. Its card says so with this badge.
PRECEDENT_BADGE = "precedent"
TITLE_MAX = 40


def short_title(title: str, limit: int = TITLE_MAX) -> str:
    """A note's title cut at a word boundary, with an ellipsis: "CLI parses each operand as int…"."""
    s = " ".join(str(title or "").split()).rstrip("…").rstrip()
    if len(s) <= limit:
        return s
    cut = s[:limit].rsplit(" ", 1)[0].rstrip(",;:") or s[:limit]
    return cut + "…"


def precedent_edit_heading(status: str, title: str, changes: str) -> str:
    """An edit to a decision, for its card: 'Edit the accepted decision “CLI parses each operand as int…”: fill in
    Consequences'. ``changes`` comes from the diff (core.scope.section_changes), never from DeepSeek."""
    which = f"the {status} decision" if status else "the decision"
    return f"Edit {which} “{short_title(title)}”: {changes}"


def money(x: Any) -> str:
    v = float(x or 0)
    return f"${v:.3f}".rstrip("0").rstrip(".") if v >= 0.01 else f"${v:.4f}".rstrip("0").rstrip(".") if v else "$0"


# Plans -------------------------------------------------------------------------------------------------------

def plan_counts(tasks: int, new: int) -> str:
    """"2 tasks · 1 new decision"."""
    parts = [plural(tasks, "task")]
    if new:
        parts.append(plural(new, "new decision"))
    return " · ".join(parts)


STATUS_PILLS = {"pending": "pending", "approved": "approved", "rejected": "rejected", "closed": "closed",
                "superseded": "superseded"}


def plan_card(title: str, summary: str, status: str, derived: bool, tasks: int, new: int,
              version: int | None = None, run: dict[str, Any] | None = None) -> dict[str, Any]:
    """A plan collapsed: its title and one-line summary, a status pill, "2 tasks · 1 new decision", and its version,
    run and "derived" pills where they apply. Nothing else."""
    pills = [STATUS_PILLS.get(status, status), plan_counts(tasks, new)]
    if version and version > 1:
        pills.append(f"v{version}")
    if run:
        pills.append("run " + run_status_phrase(run))
    if derived:
        pills.append("derived")
    return {"title": one_line(title, 80), "summary": one_line(summary), "pills": pills}


def decision_sentence(d: dict[str, Any]) -> str:
    """"New decision: the CLI parses each operand as an int, so non-numbers fail with a clear error"."""
    choice = one_line(d.get("choice"), 400).rstrip(".")
    then = one_line(d.get("consequences"), 400).rstrip(".") if d.get("consequences") else ""
    tail = f", so {then[:1].lower() + then[1:]}" if then else ""
    basis = str(d.get("basis") or "").strip()
    if basis == "new":
        return f"New decision: {choice}{tail}"
    return f"Follows {basis.removeprefix('[[').removesuffix(']]')}: {choice}{tail}"


def done_when_phrase(cmd: str) -> str:
    """What a task's done_when means in words: "the tests in `tests/test_cli.py` pass", or "`make check` succeeds"."""
    try:
        argv = shlex.split(str(cmd))
    except ValueError:
        argv = str(cmd).split()
    if "pytest" in argv or any(a.endswith("/pytest") for a in argv):
        at = next(i for i, a in enumerate(argv) if a == "pytest" or a.endswith("/pytest"))
        targets = [a for a in argv[at + 1:] if not a.startswith("-")]
        if not targets:
            return "the whole test suite passes"
        if len(targets) == 1:
            t = targets[0]
            return f"`{t.split('::')[-1]}` passes" if "::" in t else f"the tests in `{t}` pass"
        return "the tests in " + ", ".join(f"`{t}`" for t in targets) + " pass"
    return f"`{one_line(cmd, 120)}` succeeds"


def task_sentence(t: dict[str, Any]) -> str:
    """"Add a `div` subcommand. Done when: the tests in `tests/test_cli.py` pass"."""
    summary = one_line(t.get("summary"), 300).rstrip(".")
    done = "the new test fails, as it should until the next task" if t.get("goal") == "red" else \
        done_when_phrase(t.get("done_when") or "")
    return f"{summary}. Done when: {done}"


def task_facts(t: dict[str, Any]) -> list[str]:
    out = []
    if t.get("agent"):
        after = list(t.get("after") or [])
        out.append(f"Done by {t['agent']}" + (f", after {' and '.join(after)}." if after else ", from the start."))
    files = list(t.get("files") or [])
    if files:
        out.append("Changes " + ", ".join(files) + ".")
    red = list(t.get("red_test") or [])
    if red:
        out.append("Red test first: " + ", ".join(red) + ".")
    if t.get("red_test_note"):
        out.append(f"About the red test: {one_line(t['red_test_note'], 300)}")
    limits = []
    if t.get("max_iterations") is not None:
        limits.append(f"at most {plural(int(t['max_iterations']), 'iteration')}")
    if t.get("budget_usd") is not None:
        limits.append(f"{money(t['budget_usd'])} budget")
    if limits:
        out.append(("Limits: " + ", ".join(limits)) + ".")
    prot = list(t.get("protected") or [])
    if prot:
        out.append("Protected: " + ", ".join(prot) + ".")
    return out


def approval_tick(new: int) -> str:
    """The approval tick's label: what Mohamed accepts by approving."""
    if not new:
        return "Approve this plan"
    return f"I accept {'this' if new == 1 else 'these'} {plural(new, 'new decision')} as precedent"


def rejected_line(reason: str | None) -> str:
    return f"Rejected: {one_line(reason, 600)}" if reason else "Rejected."


def inside_reads(n: int) -> str:
    return f"It also read {plural(n, 'entry', 'entries')} from your set." if n else ""


def reads_empty(project: str) -> str:
    return f"Claude hasn't read anything in {project} through daedalus-mcp yet."


INSIDE_TITLE = "From your set"
SPEC_LABEL = "Written to the spec"
SUPERSEDES_LABEL = "replaces"


def read_sentence(target: str, reason: str | None) -> str:
    return f"{target}: {one_line(reason, 300)}" if reason else f"{target} (no reason given)"


def refused_sentence(r: dict[str, Any]) -> str:
    asked = f" (asked because: {one_line(r['reason'], 200)})" if r.get("reason") else ""
    return f"Refused {r.get('target')}: {one_line(r.get('refusal'), 300)}{asked}"


def plan_reads_heading(outside: int, refused: int, recorded: bool) -> str:
    if not recorded and not refused:
        return "What Claude read wasn't recorded for this plan."
    parts = [f"Claude read {plural(outside, 'file')} outside your set" if outside else
             "Claude read nothing outside your set"]
    if refused:
        parts.append(f"{plural(refused, 'read was', 'reads were')} refused")
    return "; ".join(parts) + "."


def version_changes(prev: dict[str, Any] | None, cur: dict[str, Any]) -> list[str]:
    """What changed from the previous version, in sentences (the raw diff is behind View source)."""
    if prev is None:
        return []
    out = []
    if prev.get("title") != cur.get("title"):
        out.append(f"Renamed from “{prev.get('title')}”.")
    if prev.get("summary") != cur.get("summary"):
        out.append("The summary changed.")
    pt = {t["id"]: t for t in prev.get("tasks", [])}
    ct = {t["id"]: t for t in cur.get("tasks", [])}
    for tid in ct:
        if tid not in pt:
            out.append(f"Added task {tid}: {one_line(ct[tid].get('summary'), 120)}")
        elif ct[tid] != pt[tid]:
            out.append(f"Changed task {tid}: {one_line(ct[tid].get('summary'), 120)}")
    for tid in pt:
        if tid not in ct:
            out.append(f"Removed task {tid}: {one_line(pt[tid].get('summary'), 120)}")
    pd = {d.get("choice") for d in prev.get("decisions", [])}
    cd = {d.get("choice") for d in cur.get("decisions", [])}
    for c in sorted(cd - pd, key=str):
        out.append(f"New choice: {one_line(c, 160)}")
    for c in sorted(pd - cd, key=str):
        out.append(f"Dropped choice: {one_line(c, 160)}")
    if not out:
        out.append("Only wording outside the title, tasks and decisions changed.")
    return out


# Reads ---------------------------------------------------------------------------------------------------------

def read_window_heading(plan_title: str | None, outside: int, refused: int, inside: int) -> str:
    """"While planning *Add div command*, Claude read 4 files outside your set"."""
    lead = f"While planning “{plan_title}”, Claude" if plan_title else "Claude"
    if outside:
        s = f"{lead} read {plural(outside, 'file')} outside your set"
    elif inside:
        s = f"{lead} read only what's in your set"
    else:
        s = f"{lead} read nothing yet"
    if refused:
        s += f", and {plural(refused, 'read was', 'reads were')} refused"
    return s


def read_group_sentence(g: dict[str, Any]) -> str:
    reasons = "; ".join(one_line(r, 200) for r in g.get("reasons") or [])
    times = f" ({plural(g['n'], 'read')})" if g.get("n", 1) > 1 else ""
    return f"{g['target']}{times}: {reasons}" if reasons else f"{g['target']}{times}"


# Runs ----------------------------------------------------------------------------------------------------------

# ★ Every guard, held and failed, as the sentence the checklist shows. A guard the table doesn't know still gets
# its mark from ``held``: the mark is never looked up by name.
GUARDS: dict[str, tuple[str, str]] = {
    "exit": ("The check passed.", "The check failed."),
    "baseline": ("Counts start from zero: nothing was measured at the start.",
                 "The starting counts couldn't be measured."),
    "collected": ("No fewer tests were collected than at the start.", "Fewer tests were collected than at the start."),
    "skipped": ("No more tests were skipped than at the start.", "More tests were skipped than at the start."),
    "xfailed": ("No more tests were marked xfail than at the start.",
                "More tests were marked xfail than at the start."),
    "node_ids": ("No existing tests were removed.", "Tests that existed at the start are gone."),
    "test_files": ("No test files were removed.", "Test files that existed at the start are gone."),
    "suite": ("Every test in the whole suite is still there.",
              "Tests in the whole suite are gone, or no longer collect."),
    "protected": ("Your protected files weren't touched.", "Your protected files were changed."),
    "counterfactual": ("The new test fails without the change.", "The new test doesn't fail without the change."),
    "red_test_exists": ("The red test exists.", "The red test doesn't exist."),
    "passes_at_base": ("The goal already held before any change.", "The goal didn't hold before any change."),
    "satisfied": ("It can be reported as already satisfied.", "It can't be reported as already satisfied."),
    "red_fails": ("The new test fails, as it should at this point.", "The new test doesn't fail against the code as it was."),
    "red_only_tests": ("Only test files changed.", "The task changed more than its test files."),
    "still_passing": ("Every test that passed still passes.", "Tests that used to pass don't any more."),
    "only_tests_changed": ("Only the red test's files changed.", "Files besides the red test's changed too."),
}


def guard_item(g: dict[str, Any]) -> dict[str, Any]:
    """One checklist line: ✓ or ✗ from ``held`` alone, the guard's sentence, and its detail."""
    held = g.get("held") is True
    name = str(g.get("name", ""))
    words = name.replace("_", " ")
    sentences = GUARDS.get(name, (f"The {words} guard held.", f"The {words} guard failed."))
    return {"mark": "✓" if held else "✗", "held": held, "text": sentences[0 if held else 1],
            "detail": one_line(g.get("detail"), 400)}


def guard_checklist(guards: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    return [guard_item(g) for g in guards]


STOP_PHRASES = {"checkin": "stopped at a check-in", "question": "waiting on a question",
                "daily_cap": "stopped at the daily cap", "interrupted": "interrupted", "preflight": "stopped before it began",
                "max_iterations": "out of iterations", "budget": "out of budget",
                "honest_done_refused": "stopped: a guard failed", "needs_revision": "stopped: needs a revised plan",
                "integration": "stopped: its work conflicts with the plan's branch", "final_suite": "stopped: the whole suite failed"}


def run_status_phrase(run: dict[str, Any]) -> str:
    if run.get("closed") or run.get("merged_sha"):
        return "merged"
    status, reason = run.get("status"), run.get("stop_reason")
    if status == "running":
        return "running"
    if status == "done":
        return "done"
    if status == "failed":
        return "failed: " + STOP_PHRASES.get(reason, reason or "see the tasks").removeprefix("stopped: ")
    if status == "stopped":
        return STOP_PHRASES.get(reason, f"stopped ({reason})" if reason else "stopped")
    return str(status or "not run")


def run_line(title: str, run: dict[str, Any]) -> str:
    """"Add div command: done in 1 iteration, $0.002"."""
    tasks = run.get("tasks") or []
    its = sum(int(t.get("iterations") or 0) for t in tasks)
    cost = sum(float(t.get("cost_usd") or 0) for t in tasks)
    phrase = run_status_phrase(run)
    return f"{title}: {phrase}" + (f" in {plural(its, 'iteration')}" if its else "") + f", {money(cost)}"


def run_note(run: dict[str, Any]) -> str | None:
    """The one line under a run that says what Mohamed can do with it, if anything."""
    if run.get("closed"):
        return f"Merged at {str(run.get('merged_sha') or '')[:7]}; closed."
    if run.get("failed"):
        return f"It failed ({run_status_phrase(run).removeprefix('failed: ')}): revise the plan to go further."
    if run.get("elsewhere"):
        return "Running in another process: this page only shows its state."
    if run.get("resumable") and run.get("stop_reason") == "checkin":
        return "Held at a check-in: Resume asks it again."
    return None


def task_run_sentence(t: dict[str, Any]) -> str:
    st = t.get("status")
    what = one_line(t.get("summary"), 200).rstrip(".")
    its = int(t.get("iterations") or 0)
    if st == "done":
        how = f"done in {plural(its, 'iteration')}"
    elif st == "satisfied_at_base":
        how = "already true at the start"
    elif st == "running":
        how = f"running, {plural(its, 'iteration')} so far"
    elif st == "pending":
        how = "not started"
    else:
        how = STOP_PHRASES.get(t.get("stop_reason"), st or "stopped") + (f" after {plural(its, 'iteration')}" if its else "")
    return f"{t.get('id')}: {what}. {how[:1].upper() + how[1:]}, {money(t.get('cost_usd'))}."


def iteration_sentence(i: dict[str, Any]) -> str:
    verdict = f" {one_line(i['verdict'], 200)}" if i.get("verdict") else ""
    return f"Iteration {i.get('n')}: {one_line(i.get('summary'), 200) or 'no summary'}.{verdict}".replace("..", ".")


# Worktrees -----------------------------------------------------------------------------------------------------

def worktree_line(w: dict[str, Any]) -> str:
    """"plan-ruff-line-length-v1: merged, safe to remove" or "3 commits not merged; its run is stopped at a
    check-in"."""
    name = w.get("slug") or w.get("branch") or w.get("path")
    if w.get("state") not in (None, "ok"):
        return f"{name}: {w.get('state')}; Daedalus can't read it"
    parts = []
    ahead = w.get("ahead") or 0
    if ahead:
        parts.append(f"{plural(ahead, 'commit')} not merged")
    if w.get("dirty"):
        parts.append("uncommitted changes")
    run = w.get("run")
    if not parts:
        head = "merged" + (", safe to remove" if not (run and run.get("status") == "running") else "")
    else:
        head = ", ".join(parts)
    if run:
        head += (f"; {w['task']}'s own copy, which joins {run.get('plan')} when it's done" if w.get("task") else
                 f"; its run is {run_status_phrase(run)}")
    return f"{name}: {head}"


# Lint ----------------------------------------------------------------------------------------------------------

# What one finding of each check is, as a noun phrase: "1 broken link", "2 code paths that don't exist yet".
LINT_NOUNS: dict[str, tuple[str, str]] = {
    "link-dangling": ("broken link", "broken links"),
    "link-ambiguous": ("ambiguous link", "ambiguous links"),
    "link-root": ("link to a root file", "links to root files"),
    "code-dangling": ("code path that doesn't exist yet", "code paths that don't exist yet"),
    "code-forbidden": ("code path outside the checkout", "code paths outside the checkout"),
    "fm-required": ("missing property", "missing properties"),
    "fm-list": ("property that should be a list", "properties that should be lists"),
    "fm-value": ("property with a wrong value", "properties with wrong values"),
    "name-plan": ("misnamed plan", "misnamed plans"),
    "name-question": ("misnamed question", "misnamed questions"),
    "note-stray": ("note outside the typed folders", "notes outside the typed folders"),
    "precedent": ("decision without precedent", "decisions without precedent"),
    "role": ("agent note that needs fixing", "agent notes that need fixing"),
    "section-empty": ("empty section", "empty sections"),
    "template-drift": ("template that drifted", "templates that drifted"),
    "types-json": ("Obsidian property-type problem", "Obsidian property-type problems"),
    "vault-shape": ("vault-layout problem", "vault-layout problems"),
}


def lint_group_line(path: str, findings: list[dict[str, Any]]) -> str:
    """"storage-layer.md: 1 broken link, 1 code path that doesn't exist yet"."""
    counts: dict[str, int] = {}
    for f in findings:
        counts[f["check"]] = counts.get(f["check"], 0) + 1
    parts = []
    for check, n in counts.items():
        one, many = LINT_NOUNS.get(check, (f"{check} finding", f"{check} findings"))
        parts.append(f"{n} {one if n == 1 else many}")
    return f"{path.rsplit('/', 1)[-1]}: " + ", ".join(parts)


def lint_finding_sentence(f: dict[str, Any]) -> str:
    where = f" (line {f['line']})" if f.get("line") else ""
    msg = one_line(f.get("message"), 400).rstrip(".")
    fix = one_line(f.get("fix"), 400).rstrip(".")
    return f"{msg[:1].upper() + msg[1:]}{where}. Fix: {fix}."


# Tool calls in the browser chat (commit 16e) -----------------------------------------------------------------
#
# ★ Three marks. ✓: the call ran. ✗: the call itself failed (refused, raised, bad arguments, timed out). •: it ran,
# and what it found is bad news (lint findings, a failing check): that's an answer, not a failed call.

MARK_RAN, MARK_FAILED, MARK_BAD_NEWS = "✓", "✗", "•"
LINT_SUMMARY = re.compile(r"(\d+) errors?, (\d+) warnings?, (\d+) info")


def _name(path: Any) -> str:
    """A note or file as one short name: its last part (``storage-layer.md``), an ellipsis past 48 characters."""
    text = str(path or "").rstrip("/").split(":")[-1]
    tail = text.rsplit("/", 1)[-1] or text
    return tail if len(tail) <= 48 else tail[:47] + "…"


def _quoted(text: Any, n: int = 60) -> str:
    t = " ".join(str(text or "").split())
    return f"“{t if len(t) <= n else t[:n - 1] + '…'}”"


def _lint_line(output: str) -> tuple[str, str]:
    m = LINT_SUMMARY.search(output or "")
    if not m:
        return "Ran lint", MARK_RAN
    errors, warnings = int(m.group(1)), int(m.group(2))
    if not errors and not warnings:
        return "Ran lint: no errors or warnings", MARK_RAN
    parts = [plural(errors, "error"), plural(warnings, "warning")]
    return f"Ran lint: {', '.join(p for p in parts if not p.startswith('0 '))}", MARK_BAD_NEWS


ACT_VERBS = {  # a free act, as one line in the chat; anything else is "Ran <its name in words>"
    "pending": "Listed the proposals waiting", "plans": "Listed the plans", "runs": "Looked at the plan runs",
    "cost": "Looked at the cost", "wt_list": "Listed the worktrees", "goal_list": "Listed the goal runs",
    "context_show": "Looked at Claude's context set", "context_list": "Listed the saved context sets",
    "context_log": "Looked at what Claude read", "help": "Looked at what Daedalus can do",
    "list_projects": "Listed the projects", "show_proposal": "Looked at a proposal",
}


CARD_VERBS = {  # what a card would do, in a few words: "Put up a card to …"
    "apply_proposal": "apply a change", "reject_proposal": "reject a change", "wt_merge": "merge a worktree",
    "wt_drop": "remove a worktree", "wt_new": "make a worktree", "answer_question": "answer a question",
    "promote_draft": "accept a draft", "add_source": "add a document", "new_project": "make a project",
    "goal_run": "run a goal", "goal_resume": "resume a goal", "end_session": "end the session", "quit": "quit",
    "code_start": "start coding in a worktree", "code_off": "stop coding", "review_lessons": "review the lessons",
    "approve_plan": "approve a plan", "reject_plan": "reject a plan", "run_plan": "run a plan",
}


def card_verb(command: str) -> str:
    return CARD_VERBS.get(command, command.replace("_", " "))


def _act_line(args: dict[str, Any], result: dict[str, Any] | None) -> tuple[str, str]:
    command = str(args.get("command", ""))
    sub = args.get("args") or {}
    if result and result.get("status") == "awaiting_mohamed":
        return f"Put up a card to {card_verb(command)}", MARK_RAN
    if command == "lint":
        return _lint_line((result or {}).get("output", ""))
    if command == "show_proposal" and sub.get("id"):
        return f"Looked at proposal {sub['id']}", MARK_RAN
    if command == "wt_diff" and sub.get("slug"):
        return f"Looked at what agent/{sub['slug']} changes", MARK_RAN
    if command == "switch_project" and sub.get("name"):
        return f"Switched to {sub['name']}", MARK_RAN
    if command in ("context_add", "context_rm"):
        entries = sub.get("entries") or []
        what = ", ".join(_name(e) for e in entries[:3]) + (f" and {len(entries) - 3} more" if len(entries) > 3 else "")
        verb = "Added" if command == "context_add" else "Took"
        return f"{verb} {what} {'to' if command == 'context_add' else 'out of'} Claude's context set", MARK_RAN
    return ACT_VERBS.get(command, f"Ran {command.replace('_', ' ')}"), MARK_RAN


def _run_line(args: dict[str, Any], result: dict[str, Any] | None) -> tuple[str, str]:
    argv = " ".join(str(a) for a in (args.get("argv") or []))
    r = result or {}
    if r.get("timed_out"):
        return f"Ran `{argv}`: timed out", MARK_FAILED
    code = r.get("exit_code")
    return (f"Ran `{argv}`: it passed", MARK_RAN) if code == 0 else (f"Ran `{argv}`: exit {code}", MARK_BAD_NEWS)


def _done_line(name: str, args: dict[str, Any], result: dict[str, Any] | None) -> tuple[str, str]:
    r = result or {}
    if name == "act":
        return _act_line(args, r)
    if name == "run":
        return _run_line(args, r)
    simple = {
        "read_note": lambda: f"Read {_name(args.get('ref'))}",
        "read_code": lambda: f"Read {_name(args.get('rel_path'))}",
        "list_notes": lambda: (f"Listed the notes in {args['folder']}" if args.get("folder") else "Listed the notes")
        + f": {plural(len(r.get('notes') or []), 'note')}",
        "list_files": lambda: (f"Listed the files in {args['subdir']}" if args.get("subdir") else "Listed the files")
        + f": {plural(len(r.get('files') or []), 'file')}",
        "search": lambda: f"Searched the notes for {_quoted(args.get('query'))}: "
                          f"{plural(len(r.get('hits') or []), 'hit')}",
        "backlinks": lambda: f"Looked up what links to {_name(args.get('ref'))}: "
                             f"{plural(len(r.get('backlinks') or []), 'note')}",
        "get_scope": lambda: "Looked up what's in scope",
        "find_precedent": lambda: f"Looked for precedent on {_quoted(args.get('topic'))}: "
                                  + (plural(len(r['precedents']), "found", "found") if r.get("precedents") else "none"),
        "propose_note": lambda: f"Drafted a new note, {_name(args.get('rel_path'))}",
        "propose_edit": lambda: f"Drafted an edit to {_name(args.get('rel_path'))}",
        "propose_lesson": lambda: f"Drafted a lesson, {_name(args.get('rel_path'))}",
        "ask_user": lambda: f"Asked you: {_quoted(args.get('question'), 100)}",
        "edit_code": lambda: f"Edited {_name(args.get('rel_path'))}",
        "write_code": lambda: f"Wrote {_name(args.get('rel_path'))}",
        "delete_code": lambda: f"Deleted {_name(args.get('rel_path'))}",
        "report_already_satisfied": lambda: "Said the task is already done",
        "ask": lambda: f"Asked {args.get('to')}: {_quoted(args.get('question'), 100)}",
        "write_note": lambda: f"Wrote {_name(args.get('rel_path'))}",
        "edit_note": lambda: f"Edited {_name(args.get('rel_path'))}",
        "tell": lambda: f"Told {args.get('to') or args.get('role')}: {_quoted(args.get('text'), 100)}",
        "answer": lambda: f"Answered a question, from {args.get('basis')}",
        "escalate": lambda: f"Put {plural(len(args.get('questions') or []), 'question')} to you: "
                            f"{_quoted(args.get('summary'), 100)}",
        "save_for_claude": lambda: f"Saved a question for Claude: {_quoted(args.get('why'), 100)}",
        "read_messages": lambda: "Read what the agents said to each other",
        "brief": lambda: "Updated its summary of the plan",
        "summarize": lambda: "Summed up something that waits for Mohamed",
        "order": lambda: "Put Mohamed's list in order",
        "reply": lambda: "Answered" if r.get("known", True) else "Said it doesn't know",
    }
    return (simple[name]() if name in simple else f"Ran {name.replace('_', ' ')}"), MARK_RAN


def failure_line(text: str, limit: int = 300) -> str:
    """A refusal on one line, its reasons included. A draft refusal's first line is only its header
    ("…: draft refused:"), with each reason on a line of its own, so the first line alone says nothing."""
    one = " ".join((text or "").split())
    return (one[: limit - 1] + "…" if len(one) > limit else one) or "refused"


def tool_line(name: str, args: dict[str, Any], ok: bool, result: dict[str, Any] | None, text: str) -> dict[str, str]:
    """One tool call as one line in the chat: ``{"text", "mark", "detail"}``. ``detail`` is a failure's text on
    one line (``failure_line``). ``ok`` is the call's own outcome; bad news in what it found is the • mark, never ✗."""
    if not ok:
        verb = _done_line(name, args, None)[0] if name not in ("act", "run") else f"Tried {name}"
        if name == "act":
            verb = f"Tried {str(args.get('command') or 'act').replace('_', ' ')}"
        return {"text": f"{verb}: failed", "mark": MARK_FAILED, "detail": failure_line(text)}
    line, mark = _done_line(name, args, result)
    return {"text": line, "mark": mark, "detail": ""}


# The activity feed (commit 17a): what an agent is doing right now --------------------------------------------

_NOUNS = {"decisions": "decision", "concepts": "concept", "components": "component", "practices": "practice",
          "lessons": "lesson", "questions": "question", "plans": "plan", "logs": "log", "goals": "goal",
          "experiments": "experiment", "sources": "source", "inbox": "draft"}


def note_name(target: str | None) -> str:
    """A note in words: ``alpha:concepts/search-contract.md`` is "the search contract concept"."""
    rel = str(target or "").rpartition(":")[2]
    if not rel or rel.startswith("("):
        return "a note outside the project" if rel else "a note"
    folder, _, file = rel.rpartition("/")
    stem = file.removesuffix(".md")
    if not folder and stem.isupper():
        return file if file.endswith(".md") else stem
    words = stem.removeprefix("q-").replace("-", " ").replace("_", " ").strip() or stem
    noun = _NOUNS.get(folder.split("/")[0], "note")
    return f"the {words if len(words) <= 60 else words[:59] + '…'} {noun}"


def _folder_name(target: str | None) -> str:
    vault, colon, rel = str(target or "").rpartition(":")
    rel = rel.strip("/")
    if not colon:
        return rel if rel and rel != "." else "the code"
    return f"{vault}'s {rel}" if rel else f"{vault}'s notes"


# One sentence for each of core.activity.ACTIONS, from its target and its detail (a query, a folder, a command).
DOING = {
    "read_note": lambda t, d: f"Reading {note_name(t)}",
    "read_code": lambda t, d: f"Reading {t}",
    "read_head": lambda t, d: f"Reading the start of {t}",
    "read_context": lambda t, d: "Reading the context set",
    "plan_status": lambda t, d: f"Checking how the {t} plan stands",
    "list_plans": lambda t, d: "Looking at the plans",
    "read_runs": lambda t, d: "Reading how the plan runs went",
    "list_files": lambda t, d: f"Listing the files in {_folder_name(t)}",
    "find_files": lambda t, d: f"Looking for files named {_quoted(d)}",
    "code_links": lambda t, d: f"Looking up the code behind {note_name(t)}",
    "list_notes": lambda t, d: f"Listing {_folder_name(t)}",
    "search": lambda t, d: f"Searching the notes for {_quoted(d)}",
    "search_code": lambda t, d: f"Searching the code for {_quoted(d)}",
    "backlinks": lambda t, d: f"Looking up what links to {note_name(t)}",
    "find_precedent": lambda t, d: f"Looking for precedent on {_quoted(d)}",
    "where_is": lambda t, d: f"Finding where {_quoted(d)} is",
    "propose_note": lambda t, d: f"Drafting {note_name(t)}",
    "propose_edit": lambda t, d: f"Drafting an edit to {note_name(t)}",
    "propose_context": lambda t, d: "Choosing what Claude should see",
    "submit_plan": lambda t, d: f"Submitting the {t} plan",
    "revise_plan": lambda t, d: f"Revising the {t} plan",
    "write_log": lambda t, d: f"Writing {note_name(t)}",
    "write_note": lambda t, d: f"Writing {note_name(t)}",
    "edit_note": lambda t, d: f"Editing {note_name(t)}",
    "edit_code": lambda t, d: f"Editing {t}",
    "write_code": lambda t, d: f"Writing {t}",
    "delete_code": lambda t, d: f"Deleting {t}",
    "ask_user": lambda t, d: f"Asking you: {_quoted(d, 100)}",
    "ask": lambda t, d: f"Asking {t}",
    "tell": lambda t, d: f"Telling {t}",
    "waiting": lambda t, d: waiting_for(t),
    "reply": lambda t, d: f"Answering {t}",
    "escalate": lambda t, d: "Putting a question to you",
    "save_for_claude": lambda t, d: "Saving a question for Claude",
    "read_messages": lambda t, d: "Reading what the agents said to each other",
    "brief": lambda t, d: "Updating its summary of the plan",
    "summarize": lambda t, d: "Summing up something that waits for Mohamed",
    "order": lambda t, d: "Putting Mohamed's list in order",
    "open_questions": lambda t, d: "Reading the questions saved for it",
    "suggest_answer": lambda t, d: "Suggesting an answer to Mohamed",
    "card": lambda t, d: f"Putting up a card to {card_verb(d)}",
    "run": lambda t, d: f"Running `{t}`",
    "lint": lambda t, d: "Running lint",
    "say": lambda t, d: "Thinking",
    "get_scope": lambda t, d: "Checking what's in scope",
    "act": lambda t, d: f"Running {d}",
    "report_already_satisfied": lambda t, d: "Saying the task is already done",
    "failed_call": lambda t, d: f"Tried {d}",
}


def waiting_for(who: str | None) -> str:
    """What an agent's card says while it waits for an answer (commit 19a)."""
    return "Waiting for " + {"mohamed": "you", "orchestrator": "the orchestrator"}.get(str(who), str(who))


def doing(name: str, target: str | None, detail: str = "") -> str:
    return one_line(DOING[name](target, detail))


OUTCOME_WORDS = {"ok": "done", "refused": "refused", "failed": "failed"}


def tool_result(name: str, args: dict[str, Any], ok: bool, result: dict[str, Any] | None, text: str) -> str:
    """A tool call's transcript body: the chat's own line, then a run's last lines or an edit's changed lines."""
    line = tool_line(name, args, ok, result, text)
    out = [f"{line['mark']} {line['text']}"]
    if line["detail"]:
        out.append(line["detail"])
    if ok and name == "run":
        out += str((result or {}).get("stdout_tail") or "").rstrip("\n").splitlines()[-12:]
    elif ok and name == "edit_code":
        out += changed_lines(str(args.get("old", "")), str(args.get("new", "")))
    elif ok and name == "write_code":
        out += changed_lines("", str(args.get("content", "")))
    return "\n".join(out)


def changed_lines(old: str, new: str) -> list[str]:
    import difflib

    diff = difflib.unified_diff(old.splitlines(), new.splitlines(), lineterm="", n=1)
    return [d for d in diff if not d.startswith(("---", "+++", "@@"))]


def activity_line(e: dict[str, Any]) -> str:
    """One event as ``daedalus activity`` prints it."""
    where = "".join(f" {x}" for x in (e.get("task"), f"iteration {e['iteration']}" if e.get("iteration") else None)
                    if x)
    end = f": {OUTCOME_WORDS[e['outcome']]}" if e["phase"] == "end" else ""
    return f"{e['at'][11:19]} {e['agent']}{f' ({where.strip()})' if where else ''} · {e['label']}{end}"


# The workspace (commit 17b): its top bar, its cards, its windows ---------------------------------------------

CLAUDE = ("Claude", "Writes plans in the Claude app")  # every other agent is a note in agents/ (commit 18b)
NOTHING = "Nothing to do right now"
WINDOW_NOTE = {"claude": "View only: talk to it in the Claude app"}  # the orchestrator can't message Claude
VIEW_ONLY = "View only: talk to it through the orchestrator"
BEHIND = "The activity feed is behind: what you see here may be late"


PAUSED = "Paused"
NEEDS_FIXING = "Its note needs fixing"


def about(slug: str, specialty: str) -> str:
    return specialty if slug == "orchestrator" else f"{specialty}. {WINDOW_NOTE.get(slug, VIEW_ONLY)}"


def earlier(n: int) -> str:
    return f"{plural(n, 'earlier action')} not shown here" if n else ""


def project_note(active: bool, pulled: bool) -> str:
    return "Open now" if active else "Pulled in, read only" if pulled else "Switch to it: a fresh conversation"


def chipping(working: int, total: int) -> str:
    return f"{working} of {plural(total, 'agent')} chipping away"


def waiting_for_you(n: int) -> str:
    return f"{n} waiting for you" if n else "Nothing waiting for you"


def try_count(task: str, n: int, of: int | None) -> str:
    return f"Working on {task}, try {n}" + (f" of {of}" if of else "")


# The orchestrator's event turns (commit 19b).
ORCHESTRATOR_SPENT = "The orchestrator has used its budget for this plan, so this comes straight to you."
ORCHESTRATOR_LATE = "The orchestrator took too long, so this comes straight to you."
ORCHESTRATOR_SILENT = "The orchestrator didn't settle it, so this comes straight to you."
ORCHESTRATOR_OUT = "Out of its budget for this plan: questions come straight to you"
SUMMARY_WRITING = "The orchestrator is writing a summary"
SUMMARY_NONE = "No summary"
KIND_LABELS = {"decision": "Decision", "practice": "Shared practice", "merge": "Merge", "checkin": "Check-in"}


# What an answer given without Mohamed rests on. "fact": a file shows it, and nothing was chosen.
BASIS_LABELS = {"plan": "From the plan", "decision": "From a decision", "practice": "From a shared practice", "fact": "Fact",
                None: "From its own work"}


def question_fact(who: str, task: str | None, text: str) -> str:
    return f"{who}{f' ({task})' if task else ''} asks: {text}"


def decision_heading(who: list[str]) -> str:
    return f"{' and '.join(who)} {'need' if len(who) > 1 else 'needs'} a decision from you"


CLAUDE_ASKED = "Saved for Claude. Ask it which questions are waiting."
MERGE_HEADING = "The plan {plan} is done. Merge it?"
SUITE_PASSED = "Tests: the full suite passed when the plan finished"
PRACTICE_HEADING = "A lesson from this work. Keep it for every project?"


def merge_facts(tasks: list[Any], suite: str | None, stat: str, notes: list[str], answered: int) -> list[str]:
    """What a finished plan really holds, from the records alone."""
    done = sum(t.finished for t in tasks)
    out = [f"{done} of {plural(len(tasks), 'task')} done"]
    for t in tasks:
        what = f"{t.task_id}: {t.summary}. "
        out.append(what + ("It was already true, so nothing was built for it" if t.status == "satisfied_at_base" else
                           f"Done in {plural(t.iterations, 'try', 'tries')}" if t.finished else f"Not finished ({t.status})"))
    out.append(f"Tests: {suite}" if suite else SUITE_PASSED)
    out.append(f"Files changed:\n{stat}" if "\n" in stat else f"Files changed: {stat or 'none'}")
    out.append(f"Notes agents wrote: {', '.join(notes) if notes else 'none'}")
    out.append(f"Answered without you: {answered or 'nothing'}")
    return out


def practice_facts(where: str, log: str | None, tags: list[str], text: str) -> list[str]:
    out = [f"From {where}" + (f", {log.strip('[]')}" if log else "")]
    if tags:
        out.append(f"For: {', '.join(tags)}")
    return [*out, f"What would be saved:\n{text.strip()}"]


def written(w: Any) -> str:
    return f"{'Wrote' if w.kind == 'create' else 'Edited'} {note_name(w.rel_path)}: {w.summary}"


def note_entry(w: Any) -> dict[str, Any]:
    """A note an agent wrote, in its window, with Undo."""
    return {"span": f"note-{w.change_id}", "id": 0, "at": w.at, "kind": "write", "label": written(w), "open": False,
            "outcome": "", "undo": None if w.undone_at else w.change_id, "ref": None if w.undone_at and w.kind == "create" else f"{w.project}:{w.rel_path}",
            "lines": [{"cls": "result", "text": "You undid this" if w.undone_at else "Not checked by you"}]}


def held_up(tasks: list[str]) -> str:
    return f"Held up until you answer: {', '.join(tasks)}"


def basis_line(basis: str | None, who: str) -> str:
    return f"It rests on {basis}" if basis else f"{who} answered from its own work"


def corrected(decision: str | None) -> str:
    return f"You corrected it: {decision}" if decision else ""


def event_question(asker: str, mid: str) -> str:
    return f"{asker} asked you something and is waiting (question {mid})"


def event_task(task: str, agent: str, status: str, reason: str | None, text: str | None = None) -> str:
    if status in ("done", "satisfied_at_base"):
        return f"{task} ({agent}) is done, and its work joined the plan's branch"
    return f"{task} ({agent}) {STOPPED_AT.get(str(reason), status)}" + (f": {one_line(text, 300)}" if text else "")


PLAN_STARTED, PLAN_RESUMED = "The plan started", "The plan went on from where it stopped"


def event_checkin(heading: str, task: str) -> str:
    return f"{task} is at a check-in, which only Mohamed answers: {heading}"


def event_plan(status: str, reason: str | None, text: str | None) -> str:
    if status == "done":
        return "The plan is done: every task finished and the full test suite passes"
    return f"The plan {STOPPED_AT.get(str(reason), status)}" + (f": {one_line(text, 300)}" if text else "")


def event_record(happened: list[str], did: list[str], why: str) -> str:
    """One line in the chat for an event turn, from the server's records of what its tools did."""
    return one_line(f"{'; '.join(happened)}. You " + ("; ".join(did) if did else "did nothing") + f".{' ' + why if why else ''}", 600)


STOPPED_AT = {"question": "it has a question for you", "checkin": "stopped at a check-in",
              "daily_cap": "out of today's money", "interrupted": "interrupted", "max_iterations": "out of tries",
              "budget": "out of its budget", "honest_done_refused": "a check didn't hold",
              "integration": "it conflicts with the others' work", "needs_revision": "its plan needs a revision",
              "preflight": "it couldn't start", "final_suite": "the full test suite fails"}


def stopped_run(title: str, reason: str | None) -> str:
    return one_line(f"{title}: {STOPPED_AT.get(str(reason), 'stopped')}", 80)


def ago(seconds: float) -> str:
    m = int(seconds // 60)
    return "Active just now" if m < 1 else f"Active {plural(m, 'minute')} ago"


def lint_state(errors: int, warnings: int) -> str:
    if not errors and not warnings:
        return "Lint: clean"
    return "Lint: " + ", ".join(x for x in (plural(errors, "error") if errors else "",
                                            plural(warnings, "warning") if warnings else "") if x)


def folder_label(name: str, files: int, collapsed: bool) -> str:
    return f"{name} · {files:,} files" if collapsed else name


def question(panel: str, prompt: str, name: str = "The agent") -> str:
    """An open question's heading in the workspace: the prompt without the keys a terminal needs. ``name``: who asks."""
    if panel == "checkin":
        return f"{name} has stopped to check in with you. How should it go on?"
    if panel == "satisfied":
        return f"{name} says there's nothing to change. Is that right?"
    if panel == "question":
        return f"{name} asks: {prompt}"
    if panel == "guidance":
        return f"What should {name} do instead?"
    text = re.sub(r"\[([a-z])\](?=\w)", r"\1", prompt)  # [a]ccept
    return re.sub(r"\s*\[[a-zA-Z/]+\]", "", text).strip()  # [y/N]


def checkin_facts(panel: str, d: dict[str, Any]) -> list[str]:
    """What Mohamed needs to answer a check-in, from the loop's own numbers; diffs last."""
    out: list[str] = []
    if panel == "checkin":
        out.append(f"Why now: {d.get('why')}")
        out.append(f"Try {d.get('iteration')} of {d.get('max_iterations')}, {money(d.get('total_spent'))} spent so far")
        out.append(f"Last try: {d.get('last_summary')}")
    elif panel == "satisfied":
        out.append(f"{d.get('task')}'s new test already passes: the behaviour is there, or the test proves nothing"
                   if d.get("red") else f"{d.get('task')} says the goal already holds: {d.get('evidence')}")
        out += [f"{'✓' if g['held'] else '✗'} {g['detail'] or g['name']}" for g in d.get("guards") or []]
    elif panel == "question":
        if d.get("about"):
            out.append(f"About: {', '.join(d['about'])}")
        if d.get("why"):
            out.append(f"Nobody else could answer it: {d['why']}")
    elif panel == "merge":
        out += [str(x).strip() for x in d.get("lines") or []]
    if d.get("tests_modified"):
        out.append(f"Existing tests changed: {', '.join(d['tests_modified'])}")
    out += [str(d[k]).rstrip() for k in ("note", "diff_stat", "net_config_diff", "tests_diff") if d.get(k)]
    return [x for x in out if x.strip()]


def message_entry(m: Any, viewer: str, names: dict[str, str]) -> dict[str, Any]:
    """One message between agents, for the window of ``viewer``, who sent it or got it. Plain text."""
    def who(slug: str | None) -> str:
        return {viewer: "you", "mohamed": "Mohamed"}.get(str(slug), names.get(str(slug), str(slug)))

    frm, to = who(m.asker), who(m.asked)
    if m.kind == "tell":
        head = f"{frm} told {to}"
    else:
        head = f"{frm} asked {to}"
    lines = [{"cls": "said", "text": m.text}]
    if m.about:
        lines.append({"cls": "more", "text": f"About {', '.join(m.about)}"})
    if m.passed_why:
        lines.append({"cls": "result", "text": m.passed_why})
    if m.answer is not None:
        lines.append({"cls": "result", "text": f"{who(m.answered_by)} answered".replace("you answered", "You answered")})
        lines.append({"cls": "said", "text": m.answer})
        if m.basis:
            lines.append({"cls": "more", "text": f"It rests on {m.basis}"})
    elif m.kind == "ask":
        lines.append({"cls": "result", "text": "Its task ended before an answer came" if m.holder is None else
                      waiting_for(names.get(m.holder, m.holder) if m.holder != "orchestrator" else m.holder)})
    return {"span": f"msg-{m.id}", "id": 0, "at": m.created_at, "kind": "ask", "label": head[0].upper() + head[1:],
            "open": m.holder is not None, "outcome": "", "lines": lines}


def transcript_entry(start: dict[str, Any], end: dict[str, Any] | None, said: list[tuple[str, str]]) -> dict[str, Any]:
    """One action in an agent's window: what it did, its result, and the lines it changed. Plain text."""
    lines: list[dict[str, str]] = []
    for role, body in said:
        if role != "tool":
            lines.append({"cls": "you" if role == "mohamed" else "said", "text": body})
            continue
        for i, text in enumerate(body.split("\n")):
            lines.append({"cls": "result" if i == 0 else {"+": "add", "-": "del"}.get(text[:1], "more"), "text": text})
    outcome = end["outcome"] if end else None
    if outcome in ("refused", "failed") and not said:
        lines.append({"cls": "result", "text": OUTCOME_WORDS[outcome].capitalize()})
    return {"span": start["span"], "id": start["id"], "at": start["at"], "kind": start["kind"],
            # a model call with something to show needs no "Thinking" over it
            "label": "" if start["kind"] == "say" and lines else start["label"], "open": end is None,
            "outcome": outcome or "", "lines": lines}
