"""Commit 25d, F3: no technical word on any page, outside "Every step", a plan's "More detail" and the logs.

Two nets. Every page is rendered with one thing in every state, and all its text is searched. And every sentence Daedalus can say is looked at
where it's written, so that one no state here reaches is found too: a sentence with such a word has to be on the list of the ones that are
meant for a model, for a log or for "More detail"."""

from __future__ import annotations

import ast
import datetime as dt
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_got_it import answered, kept
from test_loop import plain, proj  # noqa: F401  (a fixture)
from test_orchestrator import open_question
from test_parallel import two  # noqa: F401  (a fixture)
from test_plain_text import DONE, SUITE, a_run, asked, failed, main_moved, running, trips
from test_several import BEARER
from test_strip import planning_paused
from test_version_tree import RECORDS, everything
from test_waiting_list import LESSON_NOTE
from versions_help import finished, key, suite, w  # noqa: F401  (two are fixtures)
from web_helpers import agents_when, client, make_server, tab

import daedalus
from daedalus.app import describe, newagent, planpage, strip, versioncontrol, versiontree, waiting, workspace
from daedalus.core import items, planning, planruns, tools
from daedalus.core import plain as words
from daedalus.core.apply import reject
from daedalus.terminal import versions as acts

# What isn't text he reads: names things go by between the page and the server, and what's closed until he opens it.
NOT_TEXT = {"id", "ref", "slug", "kind", "plan", "do", "args", "go", "to", "tone", "key", "keys", "state", "status", "type", "panel", "name_of", "given", "agent", "item", "window", "sig", "at", "tip",
            "resume", "open", "waiting", "do_it", "what"}
TO_TYPE = 'lint = "ruff check"'  # a line for him to put in a file, as it has to be there
MORE = {"more", "facts"}  # an item's "More detail"
# A plan's page, above "More detail": exactly what plans.js shows there (SECTIONS).
ABOVE = ("label", "title", "plain", "plain_words", "unsettled", "newer", "actions")


def texts(x, skip=frozenset(), at: str = "") -> list[tuple[str, str]]:
    if isinstance(x, str):
        return [(at, x)]
    if isinstance(x, dict):
        return [t for k, v in x.items() if k not in NOT_TEXT | set(skip) or (k in ("state", "what", "waiting", "open", "name") and isinstance(v, str) and " " in v)
                for t in texts(v, skip, f"{at}.{k}")]
    return [t for v in x for t in texts(v, skip, at)] if isinstance(x, (list, tuple)) else []


def bad(x, skip=frozenset()) -> list[str]:
    return [f"{at}: {found} in {t!r}" for at, t in texts(x, skip) if (found := words.not_for_a_page(t.replace(TO_TYPE, "")))]


def pages(world, prompts=()) -> dict[str, list[str]]:
    """Every page of the project as it is now, with the technical words found on each."""
    s = plain(world)
    waits, works, needs = waiting.listed(s, dict(prompts)), acts.works(s), versioncontrol.needs(s)
    refs = [c["ref"] for c in planpage.cards(s, prompts)["cards"]]
    out = {"Overview, the cards": bad(workspace.agents(s)),
           "Overview, the strip": bad(strip.read(s, waits, asked=(), settling=frozenset(), works=works, needs=needs, now=dt.datetime.now(dt.UTC))),
           "Decisions": bad(waits, MORE), "Handled for you": bad({k: v for k, v in waiting.everything(s, dict(prompts)).items() if k in ("without_you", "added", "kept")}),
           "Plans": bad(planpage.cards(s, prompts)), "Versions": bad([versiontree.tree(s), needs]), "a new agent": bad(newagent.form(s))}
    for r in refs:
        d = planpage.detail(s, r, prompts)
        out[f"the page of {r}"] = bad({k: d[k] for k in ABOVE if k in d}, {"more", "drop", "setup"})
    for x in works:
        out[f"the line of {x.title}"] = bad(versiontree.item(s, x.key))
    return {k: v for k, v in out.items() if v}


# Every page, with one thing in every state ------------------------------------------------------------------------------------------------------

STATES = {
    "waits for approval": lambda t: trips(t, approve=False),
    "approved": lambda t: trips(t),
    "finished": lambda t: a_run(t, trips(t), "done", *DONE, text=SUITE),
    "clashes": lambda t: (a_run(t, trips(t), "done", *DONE, text=SUITE), main_moved(t)),
    "failed": failed,
    "the parts don't fit": lambda t: a_run(t, trips(t), "failed", *DONE, reason="final_suite", text="the full suite failed"),
    "turned down": lambda t: reject(trips(t, approve=False).id, "Not now"),
    **{f"stopped, {why}": lambda t, why=why: a_run(t, trips(t), "stopped", ("t1", "done"), ("t2", "stopped"), reason=why) for why in ("question", "checkin", "daily_cap", "interrupted", "setup")},
    "a package with its own program": lambda t: items.add("alpha", items.SCRIPT, "sharp@1.0.0"),
    "a question": lambda t: items.hand_over(open_question(t, "Which colour is the button?")),
    "answered without him": answered,
    "a lesson he kept": kept,
    "a lesson that waits": lambda t: items.add("alpha", items.PRACTICE, tools.propose_lesson(plain(t), "inbox/a.md", LESSON_NOTE.format(title="Write the test first"), "deepseek", "x").id),
    "planning paused": lambda t: items.add("alpha", items.PLANNING, planning_paused()),
    "planning": lambda t: planning.begin(planning.ask("alpha", "A map").id),
    "unanswered": lambda t: items.add("alpha", items.UNANSWERED, items.unanswered("What now?", "What now?")),
}


@pytest.mark.parametrize("state", list(STATES))
def test_no_page_says_a_technical_word(two, state) -> None:  # noqa: F811
    """Break 25d/4 target."""
    STATES[state](two)
    assert not pages(two)


def test_no_page_says_one_while_a_plan_runs(two) -> None:  # noqa: F811
    with running(two) as run:
        asked(two, run)
        items.add("alpha", items.CHECKIN, "c1", run.id, "t2")
        for panel in ("checkin", "satisfied"):
            prompt = SimpleNamespace(id="c1", panel=panel, heading=describe.question(panel, "", "Backend"), choices=("c", "s"),
                                     facts=describe.checkin_facts(panel, {"why": "it used its tries", "iteration": 2, "max_iterations": 4, "total_spent": 0.02, "last_summary": "Half of it", "task": "t2", "red": True}))
            assert not pages(two, {"c1": prompt})
        for status, why in (("running", None), ("failed", "max_iterations"), ("failed", "budget"), ("failed", "integration"), ("failed", "honest_done_refused"), ("failed", "preflight"), ("stopped", "setup")):
            planruns.set_task(run.id, "t2", status=status, stop_reason=why)
            assert not pages(two), (status, why)


@pytest.mark.parametrize(("status", "why", "done"), [r[:3] for r in RECORDS], ids=[r[0] + "-" + str(r[1]) for r in RECORDS])
def test_versions_says_none_in_any_state(w, suite, status, why, done) -> None:  # noqa: F811
    run = finished(w, "maps", {"src/maps.py": "A = 1\n"})
    if status in ("merged", "out"):
        acts.add(plain(w), key(run), runner=suite)
        if status == "out":
            acts.take_out(plain(w), [key(run)], runner=suite)
    elif status == "aside":
        acts.set_aside(plain(w), key(run))
    elif status != "running":
        planruns.set_run(run.id, status, reason=why, text="stopped")
    assert not pages(w)


def test_versions_says_none_of_a_whole_project(w, suite) -> None:  # noqa: F811
    everything(w, suite)
    s = plain(w)
    assert not pages(w)
    for p in acts.points(s):
        assert not bad(versiontree.item(s, p.key)), p.title


def test_what_reaches_the_page_says_none(two, fake) -> None:  # noqa: F811
    """The messages themselves, the form for a new agent, and what the page writes on its own."""
    a_run(two, trips(two), "done", *DONE, text=SUITE)
    with client(make_server(two, fake)) as c, tab(c) as (ws, _):
        c.get("/api/graph", headers=BEARER)
        got = agents_when(ws, lambda m: m["agents"])
        assert not bad({k: v for k, v in got.items() if k not in ("graph",)}, MORE)
        assert not bad(c.get("/api/versions", headers=BEARER).json())
        assert not bad(c.get("/api/newagent", headers=BEARER).json())
        for place in ("/nowhere/x", "relative"):  # commit 26b: what's made, and why not
            assert not bad(c.get("/api/newproject", params={"name": "Atlas", "place": place, "frontend": True}, headers=BEARER).json())
        assert not bad([v for k, v in describe._CANT_BEGIN.items() if k != "identity"]), "that one names what to type in the Terminal"
        assert not bad(c.get("/api/checkup", headers=BEARER).json())


@pytest.mark.parametrize("errors_, unchecked, skipped, nobodys", [(0, False, 0, False), (2, False, 0, False), (2, True, 0, True), (0, True, 0, False), (1, False, 3, False), (0, False, 1, True)])
def test_the_small_problems_line_says_none(errors_, unchecked, skipped, nobodys) -> None:
    for t in (describe.lint_state(errors_, unchecked, skipped, nobodys), describe.lint_problem(errors_, True), describe.lint_problem(errors_, False, nobodys)):
        assert not words.not_for_a_page(t)


def test_what_a_button_says_when_its_done_has_none_and_keeps_a_notes_own_lines() -> None:
    assert describe.on_page("approved plan trips v1 in commit abc1234:") == "approved plan trips v1:"
    assert describe.on_page("accepted decisions/x.md (source: human) in commit abc1234; it goes to every agent that asked") == "accepted decisions/x.md; it goes to every agent that asked"
    assert not words.technical(describe.on_page("merging agent/x (a plan) failed; commit or stash your changes first"))
    note = "@@ -1 +1 @@\n-We merge on Friday.\n+We merge on Monday."
    assert describe.on_page(note) == note


# Every sentence, where it's written -------------------------------------------------------------------------------------------------------------

ROOT = Path(daedalus.__file__).parent
MODEL, STEPS, DETAIL, TYPED = "a model reads it", "under Every step or in a log", "under More detail", "he typed the command, or asked for the technical version"
ON_PURPOSE = {
    "ADVISE": MODEL, "EVENT_UPDATED": MODEL, "event_merged": MODEL, "last_lint_task": MODEL, "update_task": MODEL, "fix_task": MODEL,
    "FIX_JUDGED": STEPS, "_lint_line": STEPS, "ACT_VERBS": STEPS, "CARD_VERBS": STEPS, "_act_line": STEPS, "_done_line": STEPS, "DOING": STEPS,
    "LAST_LINT": STEPS, "LAST_LINT_STOPPED": STEPS,
    "GUARDS": DETAIL, "no_changes": DETAIL, "done_when_phrase": DETAIL, "SUITE_PASSED": DETAIL, "last_lint_facts": DETAIL, "update_suite": DETAIL,
    "_COMMIT": "it takes them out", "version_technical": TYPED, "worktree_line": TYPED,
}


def sentences(path: Path) -> list[tuple[str, str]]:
    """(what it's in, the text) of every string that has a space in it, but the notes to whoever reads the code. Values that are looked up aren't sentences."""
    out = []
    for top in ast.parse(path.read_text("utf-8")).body:
        name = getattr(top, "name", "") or ast.unparse(top.targets[0] if isinstance(top, ast.Assign) else getattr(top, "target", ast.Constant("")))
        notes = {id(n.body[0].value) for n in ast.walk(top) if isinstance(n, (ast.FunctionDef, ast.ClassDef)) and n.body and isinstance(n.body[0], ast.Expr)}
        for n in ast.walk(top):
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in notes and (" " in n.value.strip() or n.value[:1].isupper()):
                out.append((name, n.value))
    return out[1:]  # the module's own


def test_every_sentence_with_such_a_word_is_one_no_page_shows() -> None:
    """Break 25d/4 target too: for a state that nothing above reaches."""
    found = [(name, t) for name, t in sentences(ROOT / "app/describe.py") if words.not_for_a_page(t.replace(TO_TYPE, ""))]
    assert not [f"{name}: {t!r}" for name, t in found if name not in ON_PURPOSE]
    assert not set(ON_PURPOSE) - {name for name, _ in found}, "it has none any more, so it needn't be on the list"


@pytest.mark.parametrize(("file", "which"), [("app/acts.py", r"_[dfc]_\w+"), ("web/server.py", r"action_line|press"), ("app/versioning.py", r".*"), ("app/strip.py", ".*"), ("app/compare.py", ".*"),
                                             ("app/newagent.py", ".*"), ("app/plainplan.py", ".*"), ("app/waiting.py", r"(?!_stat).*"), ("app/workspace.py", ".*")])
def test_what_a_card_or_a_refusal_says_has_none_either(file, which) -> None:
    """★ A card's heading and its facts are what he says yes to: they name the thing itself, in everyday words."""
    found = [(name, t) for name, t in sentences(ROOT / file) if re.fullmatch(which, name)]
    assert found and not [f"{name}: {t!r}" for name, t in found if not t.startswith("/") and words.not_for_a_page(t)]


def test_the_pages_own_words_have_none() -> None:
    """The few words the page writes itself: its labels, its hints and its buttons."""
    html = re.sub(r"<!--.*?-->", "", (ROOT / "web/static/index.html").read_text("utf-8"), flags=re.S)
    own = re.findall(r">([^<>]+)<", html) + re.findall(r'(?:title|aria-label|placeholder)="([^"]+)"', html)
    for js in (ROOT / "web/static").glob("*.js"):
        code = re.sub(r"(?m)(?:^|\s)//.*$", "", js.read_text("utf-8"))
        own += [t for t in re.findall(r'"([^"\n]*)"|`([^`]*)`', code) for t in t if re.match(r"[A-Z][a-z]+ [a-z]|[a-z]+ [a-z]+ [a-z]", t)]
    assert len(own) > 60
    assert not [t for t in own if words.not_for_a_page(t)]
