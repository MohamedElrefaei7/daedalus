"""What the workspace shows (commit 17b): the graph's files and links, the agents' cards, and their windows.

Read-only. Every sentence comes from ``describe`` and the page decides every position (``static/seats.js``).
"""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from typing import Any

from daedalus.core import activity, context, freenotes, index, items as items_, lint as linting, messages, planruns, policy, queue, roles
from daedalus.core.policy import secret_match
from daedalus.core.registry import SHARED_NAME
from daedalus.core.session import Session
from daedalus.terminal import ledger

from . import describe, errors, panels

COLLAPSE_AT = 400  # a folder with more files is one shape with a count
LOOK_BACK = 5000  # how many of an agent's actions a reference is looked for in
CLAUDE_MINUTES = 10  # Claude is here while its last read is this recent
ORCHESTRATOR, MOHAMED = messages.ORCHESTRATOR, messages.MOHAMED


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
    ctx = linting.context(session.registry, [session.active])

    def end(node: str) -> str:
        folder = folder_of(node)
        return folder if len(folders[folder]) > COLLAPSE_AT else node

    pairs: set[tuple[str, str]] = set()
    for doc, _target, _line, _key, res in linting._links(ctx):
        a = f"{doc.vault}:{doc.rel}"
        for m in res.matches if len(res.matches) == 1 else ():
            b = f"{m.vault}:{m.rel_path}"
            if a in known and b in known:
                pairs.add(tuple(sorted((end(a), end(b)))))  # type: ignore[arg-type]
    for doc, _vault, _raw, parts in linting._code_links(ctx):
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
    out = []
    for folder in sorted(folders):
        collapsed = len(folders[folder]) > COLLAPSE_AT
        name = _folder_name(folder, session.active)
        out.append({"id": folder, "collapsed": collapsed,
                    "name": describe.folder_label(name, len(folders[folder]), collapsed),
                    "files": [{"id": f, "name": f.rpartition(":")[2].rpartition("/")[2].removesuffix(".md"),
                               "note": ":" in f} for f in folders[folder]]})
    return {"project": session.active, "folders": out, "links": _links(session, known, folders),
            "agents": _near(session, folders)}


def _near(session: Session, folders: dict[str, list[str]]) -> dict[str, dict[str, int]]:
    """Every agent here, and how many of each folder's files its role covers: the page seats it near them (``static/seats.js``)."""
    owns = {r.slug: r.owns for r in roles.load(session)}
    return {slug: {folder: n for folder, inside in sorted(folders.items())
                   if (n := sum(":" not in f and policy.path_matches(f, owns.get(slug, ())) for f in inside))} for slug in team(session)}


# The agents -----------------------------------------------------------------------------------------

Mine = tuple[planruns.PlanTask, "int | None", "tuple[str, ...]"]  # a task, its tries, its files


def _working_on(session: Session) -> tuple[planruns.PlanRun | None, dict[str, Mine], dict[str, tuple[str, list[str]]]]:
    """The latest plan run, each agent's task in it (the one it's on, else the last one that stopped), and each agent's next
    task with the ones it waits for."""
    from daedalus.terminal import planrun

    run = planruns.latest(session.active)
    if run is None or run.closed:
        return None, {}, {}
    try:
        fields = {str(f.get("id")): f for f in planrun._task_fields(session, queue.get(run.plan_change_id))}
    except (queue.ProposalError, OSError, ValueError):
        return run, {}, {}
    out: dict[str, Mine] = {}
    then: dict[str, tuple[str, list[str]]] = {}
    rows = planruns.tasks(run.id)
    done = {t.task_id for t in rows if t.finished}
    for t in rows:
        f = fields.get(t.task_id, {})
        if t.status == "pending":
            then.setdefault(str(f.get("agent")), (t.task_id, [a for a in f.get("after") or () if a not in done]))
        if t.status == "running" or (t.status in ("stopped", "failed") and str(f.get("agent")) not in out):
            out[str(f.get("agent"))] = (t, f.get("max_iterations"), tuple(f.get("files") or ()))
    return run, out, then


def _worker_state(run: planruns.PlanRun | None, mine: Mine | None, waiting: str | None,
                  working: bool) -> tuple[str, str]:
    """The card's last line, when there's something to say."""
    if waiting:
        return describe.waiting_for(waiting), "warn"
    if run is not None and mine is not None:
        t, of, _files = mine
        if t.status == "running":
            return describe.try_count(t.task_id, min(t.iterations + 1, of or t.iterations + 1), of), "good"
        if not working:
            return describe.stopped_run(t.task_id, t.stop_reason), "warn"
    return "", "dim"  # its dot says it


def _not_working(run: planruns.PlanRun | None, mine: Mine | None, then: tuple[str, list[str]] | None, fix: str) -> str:
    """★ Why an agent isn't at work (commit 22a). That it has nothing to do is said only when nothing here holds it up.
    ``fix``: how its last fix stands."""
    going = run is not None and run.status == "running"
    if mine is not None and not (mine[0].status == "running" and going):
        return describe.held_task(mine[0].task_id, mine[0].stop_reason if mine[0].status in ("stopped", "failed") else "interrupted")
    if mine is not None:
        return describe.starting(mine[0].task_id)
    if then is not None:
        return describe.next_task(*then, going)
    return fix or describe.NOTHING


def team(session: Session) -> list[str]:
    """Who the graph and the cards show: every role there's a note for, and Claude while its last read is recent."""
    return [r.slug for r in roles.load(session)] + (["claude"] if _claude_age(session.active) is not None else [])


def _claude_age(project: str) -> timedelta | None:
    seen = activity.last_read(project, "claude")
    if not seen:
        return None
    age = datetime.now(timezone.utc) - datetime.fromisoformat(seen.replace("Z", "+00:00"))
    return age if age <= timedelta(minutes=CLAUDE_MINUTES) else None


def agents(session: Session, *, cards: int = 0, questions: tuple[str | None, ...] = (), items: int = 0,
           lint: errors.Sorted | None = None, spent: bool = False, about: dict[str, str] | None = None,
           first: str = "", fixing: str = "") -> dict[str, Any]:
    """Who is here, and what each is doing. ★ The roles are read from their notes every time, so a new one appears
    without a restart, and one that's wrong says why. ``cards``: action cards nobody has answered. ``questions``: who
    asked each open question (None: not an agent's). ``lint``: whose errors are whose, None until looked at.
    ``about``: what each open question is about, by who asked it. ``first``: the first thing that waits for Mohamed.
    ``fixing``: the agent whose Fix is running.
    ★ An agent waiting for an answer isn't working, and its card says what it waits for."""
    from daedalus.terminal import fixes

    project = session.active
    spans = activity.open_spans(project)
    waiting = cards + len(questions) + items
    asked = {m.asker: m for m in messages.unsettled(project)}
    about = {m.asker: m.text for m in asked.values() if m.status == messages.WAITING} | (about or {})
    questions = (*questions, *(m.asker for m in asked.values() if m.status == messages.WAITING))
    # Each agent's last fix: the item that merges it, or that it was stopped.
    to_merge = {state["agent"]: i.id for i in items_.waiting(project) if i.kind == items_.MERGE and (state := fixes.of_item(i.ref))}
    age = _claude_age(project)
    team_now = roles.load(session)
    run, tasks, then = _working_on(session)
    names = {r.slug: r.name for r in team_now if r.slug != ORCHESTRATOR}
    held = activity.holding(project)  # ★ from what is in each one's conversation, not from what it did lately

    def doing(slug: str) -> list[dict[str, Any]]:
        mine = [e for e in spans if e["agent"] == slug]
        return [] if slug in questions else [e for e in mine if e["kind"] != "say"] or mine

    free = run is None or run.status != "running"  # a fix waits for a plan
    out = []
    for r in team_now:
        acts = doing(r.slug)
        asking = r.slug in questions
        # ★ Whose answer it's waiting for (commit 19a): while its question is open it isn't chipping away.
        whom = MOHAMED if asking else next((names.get(e["target"], e["target"]) for e in spans if e["agent"] == r.slug
                                            and e["kind"] == "ask" and e["target_kind"] == "agent"), None)
        if acts:
            now = acts[-1]["label"]
        elif whom is not None or r.slug in asked:
            what = about.get(r.slug) or (asked[r.slug].text if r.slug in asked else "")
            now = describe.waiting_about(whom or names.get(asked[r.slug].holder, asked[r.slug].holder), what)
        elif r.slug == ORCHESTRATOR:
            now = describe.waiting_about(MOHAMED, first) if waiting else describe.NOTHING
        else:
            fix = describe.FIX_TO_MERGE if r.slug in to_merge else describe.FIX_STOPPED if fixes.paused(session, r.slug) else ""
            now = _not_working(run, tasks.get(r.slug), then.get(r.slug), fix)
            if r.missing and now == describe.NOTHING:  # ★ said on its card, and it isn't told it can run them (roles.load)
                now = describe.not_installed(r.missing, project)
        if r.problems:
            state, tone, now = describe.NEEDS_FIXING, "warn", describe.one_line("; ".join(r.problems), 300)
        elif r.slug == ORCHESTRATOR:
            state, tone = describe.waiting_for_you(waiting), "warn" if waiting else "good" if acts else "dim"
            asking = asking or (cards > 0 and not acts)
            if spent and not acts:
                now = describe.ORCHESTRATOR_OUT
        elif r.paused and not acts:
            state, tone = describe.PAUSED, "dim"
        else:
            state, tone = _worker_state(run, tasks.get(r.slug), whom, bool(acts))
        # ★ The orchestrator counts only while its chat is answering: a plan's own checks are recorded as its work too.
        busy = any(e["plan_run"] is None for e in acts) if r.slug == ORCHESTRATOR else bool(acts) and not whom
        wrong = len(lint.of(r.slug)) if lint is not None else 0
        if tone != "warn" and (problem := describe.lint_problem(wrong, fixing == r.slug, r.slug == ORCHESTRATOR)):
            state, tone = problem, "warn"
        out.append({"slug": r.slug, "name": r.name, "specialty": r.specialty, "working": busy, "asking": asking,
                    "dot": describe.WORKING if busy else describe.IDLE,
                    "doing": now, "state": state, "tone": tone, "lint": errors.card(lint, r.slug, free and not acts and r.active and not r.problems, to_merge.get(r.slug, "")),
                    "about": describe.about(r.slug, r.specialty), "from": _listed(held.get(r.slug, []))})
    count = describe.chipping(sum(a["working"] for a in out), len(out))
    if age is not None:
        name, specialty = describe.CLAUDE
        acts = doing("claude")
        out.append({"slug": "claude", "name": name, "specialty": specialty, "working": bool(acts), "asking": False,
                    "dot": describe.WORKING if acts else describe.IDLE,
                    "doing": acts[-1]["label"] if acts else describe.CLAUDE_QUIET, "state": describe.ago(age.total_seconds()),
                    "tone": "good" if acts else "dim", "lint": {"text": "", "lines": [], "fix": "", "check": "", "merge": "", "item": ""}, "about": describe.about("claude", specialty),
                    "from": _claudes(session)})
    return {"project": project, "agents": out, "waiting": waiting, "waiting_text": describe.waiting_for_you(waiting),
            "count": count, "count_said": f"{count} {describe.CHIPPING}"}


# Tokens by agent (commit 22.0) ------------------------------------------------------------------------

_named: dict[str, Any] = {}


def tokens(session: Session, used: tuple[tuple[str, int, int], ...]) -> list[dict[str, Any]]:
    """Today's tokens by the agent whose call it was, most first: its name, its colour's number (0: from before the ledger
    said who), and its input and output. ★ Every row of ``used`` is here, so they add up to the meter's totals."""
    # Looked up again at most every 2 seconds: while a reply streams, this is asked for at every token.
    who = (str(session.active_vault), tuple(a for a, *_ in used))
    at, was, names, slots = _named.get("last", (0.0, None, {}, {}))
    if was != who or time.monotonic() - at > 2:
        names = {r.slug: r.name for r in roles.load(session)}
        slots = ledger.colours([*names, *(a for a in who[1] if a and a not in names)])
        _named["last"] = (time.monotonic(), who, names, slots)
    rows = [{"agent": a, "name": describe.token_name(a, names.get(a)), "colour": slots.get(a, 0), "input": i, "output": o}
            for a, i, o in used if i or o]
    return sorted(rows, key=lambda r: (-r["input"] - r["output"], r["name"]))


# What Claude sees, and what each agent is working from (commit 21b) -----------------------------------

def seen(session: Session) -> dict[str, Any]:
    """Claude's set as the graph shows it: each file it stands for and why it's there, how much it is, what a folder
    in it leaves out, the saved sets, and the picker's last change."""
    project = session.active
    view = panels.context_view(session)
    chosen: dict[str, str] = {}
    left: list[str] = []
    for e in view["entries"]:
        if not e["is_dir"]:
            if not e["problems"]:
                chosen[e["path"]] = describe.in_the_set(e["reason"])
            continue
        why = describe.in_the_set(e["reason"], e["path"])
        for f in e["paths"]:
            chosen.setdefault(f, why)
        skipped = list({s["path"]: s for s in view["skipped"] if s["path"].startswith(e["path"])}.values())
        if skipped:  # ★ said for as long as the folder is in the set
            left.append(describe.left_out(skipped, e["path"]))
    gone = [p for e in view["entries"] if not e["is_dir"] for p in e["problems"]]
    left += [describe.one_line(f"Can't be read now: {p}", 300) for p in gone]
    last = context.picks(project, 1)
    pick = None
    if last and (last[0].status == "over_cap" or (last[0].status == "applied" and context.snapshot(project) == last[0].after)):
        pick = {"id": last[0].id, "waits": last[0].status == "over_cap",
                "line": describe.pick_line(last[0].as_dict(), context.tokens(view["soft_cap"]))}
    return {"project": project, "button": describe.claude_sees(len(chosen)), "files": chosen,
            "folders": [e["path"] for e in view["entries"] if e["is_dir"]],
            "now": describe.set_now(len(chosen), view["total_tokens"], context.tokens(view["soft_cap"])),
            "over": view["over"], "hint": describe.SET_HINT, "hidden": list(describe.NAMES_HIDDEN), "left": left, "pick": pick,
            "saved": [{"name": s["name"], "active": s["active"], "text": describe.plural(s["entries"], "entry", "entries")}
                      for s in view["saved"]]}


def _listed(files: list[str]) -> dict[str, Any]:
    return {"line": describe.working_from(len(files)), "files": files,
            "rows": [{"text": f, "ref": f if ":" in f else ""} for f in files]}


def _claudes(session: Session) -> dict[str, Any]:
    """What Claude read in its latest window: refused reads first, then what it read outside the set, then in it."""
    view = panels.reads_view(session)
    groups = view["outside"] + view["inside"]
    files: list[str] = []
    for g in groups:
        files += _in_folder(session, g["target"]) if g["kind"] == "code" and g["target"].endswith("/") else [g["target"]]
    return {"line": describe.working_from(len(groups), len(view["refused"]), claude=True), "files": list(dict.fromkeys(files)),
            "rows": [{"text": describe.refused_sentence(r), "ref": ""} for r in view["refused"]]
            + [{"text": describe.read_group_sentence(g), "ref": g["target"] if g["kind"] == "note" else ""} for g in groups]}


_folder_seen: dict[tuple[str, str, str], tuple[float, list[str]]] = {}  # the cards are made twice a second


def _in_folder(session: Session, folder: str) -> list[str]:
    key = (session.active, str(session.active_repo), folder)
    at, found = _folder_seen.get(key, (0.0, []))
    if not at or time.monotonic() - at > 30:
        found = context.dir_files(session, folder)[0]
        _folder_seen[key] = (time.monotonic(), found)
    return found


# The windows ----------------------------------------------------------------------------------------

def about_entry(session: Session, ref: str) -> str | None:
    """What an entry of a window is, for the orchestrator (commit 21c), from the records: ``<agent>/<the entry's id>``, and ``#<n>``
    for a line after its first. None: there's no such entry."""
    agent, _, rest = ref.partition("/")
    span, _, n = rest.partition("#")
    line = int(n) if n.isdigit() else 0
    names = {"claude": "Claude", **{r.slug: r.name for r in roles.load(session)}}
    if agent not in names or not span:
        return None
    got = transcript(session, agent, limit=LOOK_BACK)
    e = next((e for e in [*got["entries"], *got["messages"]] if e["span"] == span), None)
    if e is None or (n and line >= len(e["lines"])):
        return None
    return describe.about_entry(e, names[agent], agent == ORCHESTRATOR, line)


def transcript(session: Session, agent: str, event: int = 0, row: int = 0,
               back_to: tuple[str, str, int] | None = None, limit: int = 500) -> dict[str, Any]:
    """An agent's actions in their real order, whole: the latest ones, or those with anything new since a cursor.
    ★ From the feed's file, not from what the graph had time to show."""
    got = activity.transcript(session.active, agent, event, row, limit, back_to=back_to)
    names = {r.slug: r.name for r in roles.load(session)}
    # A message is stored once and shown in both its windows, so the calls that sent it show nothing of their own.
    ours = [t for t in got["actions"] if not (t[0]["kind"] in ("ask", "answer") and t[0]["target_kind"] == "agent"
                                              and t[0]["target"] != MOHAMED and (t[1] or {}).get("outcome") in (None, "ok"))]
    wrote = freenotes.by_agent(session.active, agent)  # so is a note it wrote, which has its own entry, with Undo
    refs = {f"{w.project}:{w.rel_path}" for w in wrote}
    ours = [t for t in ours if not (t[0]["kind"] == "write" and t[0]["target"] in refs and (t[1] or {}).get("outcome") == "ok")]
    turns = activity.spans_labelled(session.active, agent, describe.EVENT_TURN) if agent == ORCHESTRATOR else []

    def turn_of(e: dict[str, Any]) -> str:
        """The event turn a step is part of: it has one turn at a time, and a plan's own checks are in no turn."""
        return next((t["span"] for t in turns if t["start"] <= e["id"] <= (t["end"] or e["id"])), "") if e["plan_run"] is None else ""

    answers = [describe.answer_entry(item, at, [names.get(a, a) for a in who], text)
               for item, at, who, text in messages.answers_by_mohamed(session.active)] if agent == ORCHESTRATOR else []
    return {"project": session.active, "agent": agent, "event": got["event"], "row": got["row"],
            "earlier": describe.earlier(got["earlier"]), "words": describe.STEP_WORDS,
            "entries": [describe.transcript_entry(*t, turn_of(t[0])) for t in ours],
            "messages": [describe.message_entry(m, agent, names) for m in messages.of_agent(session.active, agent)]
            + [describe.note_entry(w, w.change_id > freenotes.checked_upto(w.project, w.rel_path)) for w in wrote] + answers}
