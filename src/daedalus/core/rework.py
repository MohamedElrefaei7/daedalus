"""When only the way of working changes (commit 25c): a part of a plan that got stuck is split into smaller pieces, or gets more tries.

★ Mohamed decided on Dec 29 that this doesn't need him, and only his switch takes that back (``versions.SETTINGS``, "ways"). It holds exactly
when the server can show that everything he'd notice stays the same (``differences``): what the plan adds, which files may change, what it may
cost, and every check. Nobody's word counts for that, and no model sees a way round it: a change that differs in any of these is his to decide.

★ An approved plan is still never edited. The change is the plan's next version, made by the server from the one he approved, with one part
replaced. Its record says "by his standing setting", or that he chose it himself. It's done at most ``MOST`` times for a plan without him."""

from __future__ import annotations

import posixpath
import re
import shlex
from contextlib import closing
from dataclasses import dataclass
from typing import Any

from . import activity, planning, planruns, plans, queue, versions
from .codelint import SUPPRESSIONS
from .errors import ProposalError
from .notes import load_frontmatter, split_frontmatter
from .planruns import PlanRun, PlanTask
from .session import Session
from .versions import ASKED, STANDING

MOST = 2  # a third time something bigger is wrong, and he's asked
MAX_PIECES = 4
LEAST = 0.005  # dollars for one piece: with less there's nothing to work with
PIECE_KEYS = ("does", "files", "red_test", "done_when", "tries", "adds", "budget_usd")
_LOOSER = re.compile(r"noqa|type\s*:\s*ignore|no_type_check|\b(?:" + "|".join(SUPPRESSIONS) + r")\b", re.I)


class NotTheSame(ProposalError):
    """★ Something he'd notice would change, so it's his. ``what``: each thing, as ``differences`` names it."""

    def __init__(self, what: list[tuple[str, str]]) -> None:
        super().__init__("this changes more than the way of working, so it's Mohamed's to decide: " + "; ".join(t for _, t in what))
        self.what = what


class CantRework(ProposalError):
    pass


@dataclass(frozen=True)
class Rework:
    id: str
    project: str
    slug: str
    was: int  # the version that got stuck
    now: int  # the one that goes on
    from_run: str
    task: str
    pieces: int  # 1: only more tries
    who: str  # STANDING or ASKED
    created_at: str


# What stays the same ----------------------------------------------------------------------------------------------------------

def _files(tasks: list[dict[str, Any]], key: str = "files") -> set[str]:
    return {posixpath.normpath(str(f)).casefold() for t in tasks for f in t.get(key) or []}


def _money(t: dict[str, Any]) -> float:
    b = t.get("budget_usd")
    return float(b) if isinstance(b, (int, float)) and not isinstance(b, bool) and b == b else float("inf")


def _words(command: Any) -> tuple[tuple[str, ...], frozenset[str]]:
    """(the command without what it looks at, what it looks at)"""
    try:
        words = shlex.split(str(command or ""))
    except ValueError:
        return (str(command),), frozenset()
    at = frozenset(posixpath.normpath(w) for w in words[1:] if not w.startswith("-") and re.search(r"/|\.py\b|::|\.(?:test|spec)\.", w))
    return tuple(w for w in words if posixpath.normpath(w) not in at), at


def _still_run(check: Any, now: list[Any]) -> bool:
    """Whether a check still runs whole: by itself, or as the same command over all the same places in several goes."""
    how, at = _words(check)
    same = [w for c in now if (w := _words(c))[0] == how]
    return any(w == (how, at) for w in same) or bool(at) and at <= frozenset().union(*(w[1] for w in same))


def differences(old: dict[str, Any], new: dict[str, Any], step: str, spent: float = 0.0) -> list[tuple[str, str]]:
    """★ Everything he'd notice, or that's checked less, between two versions of a plan's properties when ``step`` is worked on another way.
    [] is the only thing that means "the same". ``spent``: what ``step`` has cost already."""
    out: list[tuple[str, str]] = []
    was = {str(t.get("id")): t for t in old.get("tasks") or []}
    if step not in was:
        return [("steps", f"there's no {step} in the plan")]
    mine, others = was[step], {k: t for k, t in was.items() if k != step}
    now = {str(t.get("id")): t for t in new.get("tasks") or []}
    if len(now) != len(new.get("tasks") or []):
        out.append(("steps", "two tasks have the same id"))
    if any(now.get(k) != t for k, t in others.items()):
        out.append(("steps", "another task changes too"))
    for key, called in (("title", "its title"), ("summary", "its summary"), ("spec", "what it was written from"), ("leaves_alone", "what it leaves alone"),
                        ("not_included", "what it doesn't include"), ("packages", "what it installs"), ("checks", "how it's tested"), ("ideas", "what it suggests besides"), ("unseen", "what it settled by itself")):
        if (old.get(key) or None) != (new.get(key) or None):
            out.append(("words", f"{called} changes"))
    decided = lambda fm: [(d.get("category"), d.get("choice")) for d in fm.get("decisions") or []]  # noqa: E731
    if decided(old) != decided(new) or any(d.get("basis") == "new" for d in new.get("decisions") or []) or new.get("choices"):
        out.append(("decided", "what's decided changes"))
    pieces = [t for k, t in now.items() if k not in others]
    if not pieces:
        return [*out, ("checks", f"{step} is gone")]
    if any(t.get("adds") != mine.get("adds") for t in pieces):
        out.append(("adds", f"what it adds changes: “{mine.get('adds') or mine.get('summary')}”"))
    if any(t.get("source") != mine.get("source") for t in pieces):  # ★ or where that comes from: a way of working never adds an idea (commit 26c)
        out.append(("adds", "where what it adds comes from changes"))
    if _files(pieces) != _files([mine]):
        differ = sorted(_files(pieces) ^ _files([mine]))
        out.append(("files", f"the files that may change aren't the same: {', '.join(differ)}"))
    if sum(map(_money, pieces)) + spent > _money(mine) + 1e-9:
        out.append(("budget", f"it would cost more than the ${_money(mine):.2f} it may"))
    less = [str(mine.get("done_when"))] if not _still_run(mine.get("done_when"), [t.get("done_when") for t in pieces]) else []
    fail = {r for t in pieces for r in plans.must_fail(t)}
    less += [r for r in plans.must_fail(mine) if r not in fail]
    may = {r for r, _ in plans.may_pass(mine)}
    less += [f"{r} may pass from the start" for t in pieces for r, _ in plans.may_pass(t) if r not in may]
    if not _files([mine], "protected") <= _files(pieces, "protected"):
        less.append("a protected file isn't protected any more")
    if any((t.get("goal"), t.get("agent")) != (mine.get("goal"), mine.get("agent")) for t in pieces):
        less.append("another agent does it, or it's another kind of task")
    if not set(mine.get("after") or []) <= {a for t in pieces for a in t.get("after") or []}:
        less.append("it no longer waits for what it waited for")
    if any(_LOOSER.search(str(t.get("summary"))) and _LOOSER.findall(str(t.get("summary"))) != _LOOSER.findall(str(mine.get("summary"))) for t in pieces):
        less.append("the code style is checked less")
    if less:
        out.append(("checks", f"less is checked: {'; '.join(less)}"))
    return out


# The next version ----------------------------------------------------------------------------------------------------------------

def approved(session: Session, run: PlanRun) -> tuple[dict[str, Any], str]:
    """(the approved plan's properties as its next version would be given them, its text)"""
    rel = f"{plans.FOLDER}/{run.slug}-v{run.version}.md"
    raw, body = split_frontmatter((session.active_vault / rel).read_text("utf-8"))
    fm = load_frontmatter(raw or "")[0]
    given = {k: v for k, v in fm.items() if k in plans.CLAUDE_KEYS}
    # What was new is decided now, by the note his approval wrote.
    given["decisions"] = [{**{k: v for k, v in d.items() if k != "note"}, "basis": d["note"] if d.get("basis") == "new" and d.get("note") else d.get("basis")}
                          for d in fm.get("decisions") or []]
    given["choices"] = []
    return given, plans.view(f"---\n{raw}\n---\n{body}", rel).body


def pieces_problems(pieces: Any) -> list[str]:
    if not isinstance(pieces, list) or not 1 <= len(pieces) <= MAX_PIECES or not all(isinstance(p, dict) for p in pieces):
        return [f"pieces: 1 to {MAX_PIECES} of {{does, files, red_test, done_when, tries}}; one means the same work with more tries"]
    out = [f"pieces[{n}]: unknown {', '.join(x)}" for n, p in enumerate(pieces, 1) if (x := sorted(set(p) - set(PIECE_KEYS)))]
    if len(pieces) > 1:
        out += [f"pieces[{n}].{k}: missing" for n, p in enumerate(pieces, 1) for k in ("does", "files", "red_test") if not p.get(k)]
    return out


def composed(fm: dict[str, Any], step: str, pieces: list[dict[str, Any]], spent: float) -> dict[str, Any]:
    """The plan with ``step`` as these pieces, one after the other. What a piece doesn't say stays as the step has it; the money is what the
    step has left, shared out."""
    mine = next((t for t in fm["tasks"] if str(t.get("id")) == step), None)
    if mine is None:
        raise CantRework(f"there's no {step} in the plan")
    first = max((int(str(t["id"])[1:]) for t in fm["tasks"]), default=0) + 1
    ids = [f"t{first + n}" for n in range(len(pieces) - 1)] + [step]  # ★ the last keeps its name, so what waits for it still does
    share = max(0.0, _money(mine) - spent) / len(pieces)
    made = []
    for n, (tid, p) in enumerate(zip(ids, pieces)):
        t = {**mine, "id": tid, "after": list(mine.get("after") or []) if n == 0 else [ids[n - 1]], "budget_usd": int(share * 10_000) / 10_000}
        if len(pieces) > 1:
            t["summary"] = f"{' '.join(str(p['does']).split()).rstrip('.')}. This is piece {n + 1} of {len(pieces)} of: {mine['summary']}"
        t.update({k: p[k] for k in ("files", "red_test", "done_when", "adds", "budget_usd") if p.get(k) is not None})
        if p.get("tries") is not None:
            t["max_iterations"] = p["tries"]
        made.append(t)
    return {**fm, "tasks": [x for t in fm["tasks"] for x in (made if t is mine else [t])]}


def spent_on(t: PlanTask) -> float:
    from daedalus.terminal import ledger

    return max(t.cost_usd or 0.0, ledger.spent(run_id=t.run_id) if t.run_id else 0.0)


def stuck(session: Session, run: PlanRun) -> PlanTask:
    """The one part of a plan that failed and can be worked on another way, or CantRework."""
    if run.status != "failed" or run.closed:
        raise CantRework("the plan isn't stuck")
    bad = [t for t in planruns.tasks(run.id) if t.status == "failed"]
    if len(bad) != 1:
        raise CantRework("more than one part of it failed" if bad else "none of its parts failed")
    if plans.versions(session, run.slug)[-1].version != run.version:
        raise CantRework("there's a newer version of it")
    if planning.waiting(session.active, f"{run.slug}-v{run.version}"):
        raise CantRework("Mohamed asked Claude to change it")
    return bad[0]


def look(session: Session, run: PlanRun, step: str, pieces: Any) -> tuple[dict[str, Any], str, list[tuple[str, str]]]:
    """(the next version's properties, its text, ★ what wouldn't be the same)"""
    bad = stuck(session, run)
    if step != bad.task_id:
        raise CantRework(f"{step} isn't what's stuck: {bad.task_id} is")
    if wrong := pieces_problems(pieces):
        raise CantRework("; ".join(wrong))
    fm, body = approved(session, run)
    spent = spent_on(bad)
    new = composed(fm, step, pieces, spent)
    if any(_money(t) < LEAST for t in new["tasks"]):
        return new, body, [("budget", "it has used the money it may cost")]
    if not (sum(int(p.get("tries") or 0) for p in pieces) > 0 or len(pieces) > 1):
        raise CantRework("pieces: say how many tries it gets")
    return new, body, differences(fm, new, step, spent)


def only_way(session: Session, run: PlanRun | None, work: Any) -> bool:
    """★ Whether an option changes nothing but the way of working. False whenever that can't be shown."""
    if run is None or not isinstance(work, dict):
        return False
    try:
        new, body, differ = look(session, run, str(work.get("task") or ""), work.get("pieces"))
        if not differ:
            plans.check_version(session, f"{run.slug}-v{run.version}", new, body)
        return not differ
    except (ProposalError, OSError, ValueError, KeyError, TypeError):
        return False


def carry_out(session: Session, run: PlanRun, step: str, pieces: Any, who: str) -> Rework:
    """★ The next version, approved by his standing setting (or because he chose it), with the record of it. Nothing is written unless
    everything he'd notice is the same. It doesn't start it: ``waiting_to_start`` does the telling."""
    if who == STANDING:
        if versions.setting(session.active, "ways") != "handle":
            raise CantRework("Mohamed wants to be asked first")
        if len(of_plan(session.active, run.slug)) >= MOST:
            raise CantRework(f"this plan was changed {MOST} times without him already, so something bigger is wrong: it's his")
    new, body, differ = look(session, run, step, pieces)
    if differ:
        raise NotTheSame(differ)
    ref = f"{run.slug}-v{run.version}"
    sent = plans.revise(session, "deepseek", ref, new, f"{body}\n\n{_said(who, step, len(pieces))}")
    try:
        plans.approve_plan(session, sent.proposal.id, by=_BY[who])
    except BaseException:
        from .apply import reject

        reject(sent.proposal.id, "it couldn't be approved")
        raise
    made = Rework(queue.new_id(), session.active, run.slug, run.version, sent.version, run.id, step, len(pieces), who, activity.now())
    with closing(queue.connect()) as con:
        con.execute("INSERT INTO reworks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", tuple(getattr(made, f) for f in Rework.__dataclass_fields__))
    return made


_BY = {STANDING: "by his standing setting", ASKED: "Mohamed chose it"}


def _said(who: str, step: str, pieces: int) -> str:
    how = f"{step} is done in {pieces} pieces" if pieces > 1 else f"{step} gets more tries"
    return f"### What changed\n\nOnly the way of working: {how}. What it adds, its files, its budget and its checks are the same. ({_BY[who]})"


# The records ------------------------------------------------------------------------------------------------------------------------

def _rows(where: str, *args: Any) -> list[Rework]:
    with closing(queue.connect()) as con:
        return [Rework(*r) for r in con.execute(f"SELECT {', '.join(Rework.__dataclass_fields__)} FROM reworks WHERE {where} ORDER BY id", args)]


def all_of(project: str) -> list[Rework]:
    return _rows("project = ?", project)


def of_plan(project: str, slug: str) -> list[Rework]:
    """★ Those that went ahead without him: they're what's counted."""
    return _rows("project = ? AND slug = ? AND who = ?", project, slug, STANDING)


def made(project: str, slug: str, version: int) -> Rework | None:
    """What this version came from, if it's one of these."""
    return next(iter(_rows("project = ? AND slug = ? AND now = ?", project, slug, version)), None)


def runs_of(project: str) -> dict[tuple[str, int], PlanRun]:
    return {(r.slug, r.version): r for r in reversed(planruns.runs(project))}


def carried(project: str) -> set[str]:
    """The runs whose work went on in another version's: they aren't a piece of work of their own any more."""
    runs = runs_of(project)
    return {r.from_run for r in all_of(project) if (r.slug, r.now) in runs}


def waiting_to_start(session: Session) -> str:
    """The plan that should go on now, or ""."""
    runs = runs_of(session.active)
    return next((f"{r.slug}-v{r.now}" for r in all_of(session.active) if (r.slug, r.now) not in runs and plans.versions(session, r.slug)[-1].version == r.now), "")


__all__ = ["ASKED", "STANDING", "CantRework", "MOST", "NotTheSame", "Rework", "all_of", "approved", "carried", "carry_out", "composed", "differences", "look", "made", "of_plan", "only_way",
           "spent_on", "stuck", "waiting_to_start"]
