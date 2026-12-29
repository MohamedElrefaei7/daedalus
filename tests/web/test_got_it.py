"""Commit 24a: "Got it", uploads by the name he gave them, decisions called by his question, and steps that say what was read."""

from __future__ import annotations

import pytest
from test_loop import plain, proj  # noqa: F401  (proj is a fixture)
from test_orchestrator import open_question
from test_parallel import two  # noqa: F401  (a fixture)
from test_several import BEARER, several
from test_waiting_list import LESSON_NOTE
from web_helpers import action, agents_when, client, tab

from daedalus import toolset
from daedalus.app import describe, panels, planpage, reading, waiting, workspace
from daedalus.core import accept, activity, context, items, lint, messages, planning, planruns, queue, titles, tools
from daedalus.core.apply import apply
from daedalus.core.ingest import ingest


# Got it -------------------------------------------------------------------------------------------------------------------------

def answered(w, text: str = "Which file holds the rows?", run: str | None = None) -> str:
    """A question the orchestrator answered without him."""
    s = plain(w)
    m = messages.ask(s, messages.Place("alpha", "backend", "r1", 1, run, "t1" if run else None, "[[agents/backend]]"), "orchestrator", text)
    messages.reply(s, m, "src/a.py", "orchestrator", basis="src/a.py", basis_kind="fact")
    return m.id


def kept(w, name: str = "tests-first") -> str:
    p = tools.propose_lesson(plain(w), f"inbox/{name}.md", LESSON_NOTE.format(title=name), "deepseek", "x")
    apply(w.session, p.id)
    with activity.mohamed():
        accept.promote(plain(w), f"shared:inbox/{name}.md")
    return f"shared:lessons/{name}.md"


def shown(w) -> list[str]:
    s = plain(w)
    return [f"answer:{a['id']}" for a in waiting.without_you(s)] + [f"kept:{r['ref']}" for r in waiting.kept(s)["rows"]]


def test_a_cleared_item_stays_away_after_a_restart(two) -> None:  # noqa: F811
    """Break 1 target: another process, with nothing but the records, has the same list."""
    import subprocess
    import sys

    left = answered(two)
    waiting.got_it(plain(two), [f"answer:{answered(two, 'Which test covers it?')}", f"kept:{kept(two)}"])
    code = ("import sys; from pathlib import Path; from types import SimpleNamespace as N; from daedalus.core import queue, messages, accept, items; "
            "queue.STATE_ROOT = Path(sys.argv[1]); s = N(registry=N(shared=Path(sys.argv[2])));"
            "print([m.id for m in messages.without_mohamed('alpha')], [k.ref for k in accept.kept(s) if k.ref not in items.cleared('shared', 'kept')])")
    out = subprocess.run([sys.executable, "-c", code, str(queue.STATE_ROOT), str(two.shared)], capture_output=True, text=True, timeout=60)
    assert out.stdout.strip() == f"{[left]} []", f"a cleared item came back after a restart {out.stderr[-300:]}"
    assert shown(two) == [f"answer:{left}"], "a cleared item came back"


def test_got_it_is_for_good_on_every_page_and_after_a_restart(two) -> None:  # noqa: F811
    srv, _ = several(two, {})
    a, b, ref = answered(two), answered(two, "Which test covers it?"), kept(two)
    before = activity.snapshot("alpha")["events"]
    with client(srv) as c, tab(c) as (one, _), tab(c) as (other, _):
        c.get("/api/graph", headers=BEARER)
        assert action(one, "got_it", {"what": [f"answer:{a}"]})["ok"]
        for ws in (one, other):
            left = agents_when(ws, lambda m: [x["id"] for x in m["without_you"]] == [b])
            assert left["kept"]["rows"], "it cleared more than the one he pressed"
        assert action(one, "got_it", {"what": [f"answer:{b}", f"kept:{ref}"]}, aid="a2")["ok"]
        agents_when(other, lambda m: not m["without_you"] and not m["kept"]["rows"])
    srv2, _ = several(two, {})  # a new server on the same records
    with client(srv2) as c, tab(c) as (ws, _):
        c.get("/api/graph", headers=BEARER)
        got = agents_when(ws, lambda m: True)
        assert (got["without_you"], got["kept"]["rows"]) == ([], []), "a cleared item came back after a restart"
    assert [messages.get(m).answer for m in (a, b)] == ["src/a.py"] * 2 and (two.shared / "lessons/tests-first.md").is_file()
    assert [e["id"] for e in activity.snapshot("alpha")["events"]][:len(before)] == [e["id"] for e in before], "its record is gone from the feed"


def test_a_plans_page_keeps_the_answers_he_cleared(two) -> None:  # noqa: F811
    run = planruns.create(plan_change_id=queue.new_id(), project="alpha", slug="mathx", version=1, branch="b", worktree_path=str(two.alpha_repo),
                          wt_slug="w", task_rows=[("t1", "A")])
    m = answered(two, run=run.id)
    waiting.got_it(plain(two), [f"answer:{m}"])
    assert waiting.without_you(plain(two)) == [] and [x["id"] for x in waiting.without_you(plain(two), run.id)] == [m]


def test_it_clears_only_what_he_was_shown_and_never_what_needs_him(two) -> None:  # noqa: F811
    """Break 2 target. The page sends the rows it shows; whatever it sends, a question stays."""
    srv, _ = several(two, {})
    a, q = answered(two), open_question(two)
    held = items.hand_over(q)
    seen = shown(two)
    late = answered(two, "It came while he was reading")
    with client(srv) as c, tab(c) as (ws, _):
        for i, bad in enumerate((f"answer:{q.id}", f"answer:{held.item}", f"answer:{late[:-1]}")):
            assert not action(ws, "got_it", {"what": [*seen, bad]}, aid=f"b{i}")["ok"], "a question was cleared away"
        for i, bad in enumerate((f"question:{q.id}", held.item, "kept:alpha:decisions/storage-engine.md", "all")):
            assert not action(ws, "got_it", {"what": [bad]}, aid=f"c{i}")["ok"]
        assert shown(two) == [f"answer:{late}", f"answer:{a}"], "a refused press cleared something"
        assert action(ws, "got_it", {"what": seen}, aid="ok")["ok"]
    assert shown(two) == [f"answer:{late}"], "what arrived after he looked was cleared, or what he pressed wasn't"
    assert [i["id"] for i in waiting.listed(plain(two))] == [held.item] and messages.get(q.id).status == messages.WAITING


# A file he uploaded keeps its name -----------------------------------------------------------------------------------------------

def upload(w, tmp_path, name: str, title: str, where: str = "one") -> str:
    (tmp_path / where).mkdir(exist_ok=True)
    src = tmp_path / where / name
    src.write_text(f"# {title}\n\nHow the {title} are written, and why each one is as long as it is.\n")
    return ingest(w.session, src).rel_path


def test_an_upload_is_found_by_the_name_he_gave_it(two, tmp_path) -> None:  # noqa: F811
    """Break 3 target: for him (/open and the graph), for the orchestrator (its tools), and for Claude (the same ones)."""
    rel = upload(two, tmp_path, "PROMPTING.md", "House rules")
    for n in range(4):  # notes that talk about it all day come after it
        (two.alpha / f"concepts/about-{n}.md").write_text("# About\n\n" + "PROMPTING.md PROMPTING.md prompting.md\n" * 9)
    assert "prompting" not in rel
    for s in (plain(two), context._claude(plain(two))):
        for asked in ("PROMPTING.md", "prompting.md", "PROMPTING", "“PROMPTING.md”"):
            first = toolset.search(s, asked)["hits"][0]
            assert (first["rel_path"], first.get("uploaded_as")) == (rel, "PROMPTING.md"), asked
        assert toolset.read_note(s, "PROMPTING.md")["rel_path"] == rel
    assert "uploaded_as" not in toolset.search(plain(two), "storage")["hits"][0], "a note isn't an upload"
    assert panels.note(plain(two), "PROMPTING.md")["ref"] == f"alpha:{rel}"
    files = {f["id"]: f["name"] for d in workspace.graph(plain(two))["folders"] for f in d["files"]}
    assert files[f"alpha:{rel}"] == "PROMPTING.md"


def test_two_uploads_with_one_name_stay_apart_and_both_are_shown(two, tmp_path) -> None:  # noqa: F811
    a, b = upload(two, tmp_path, "notes.md", "Reader rules"), upload(two, tmp_path, "notes.md", "Writer rules", "two")
    assert a != b
    hits = toolset.search(plain(two), "notes.md")["hits"]
    assert {h["rel_path"] for h in hits if h.get("uploaded_as") == "notes.md"} == {a, b} == {h["rel_path"] for h in hits[:2]}
    with pytest.raises(tools.RefError) as e:
        toolset.read_note(plain(two), "notes.md")
    assert a in str(e.value) and b in str(e.value), "one of the two was picked for him"
    names = [f["name"] for d in workspace.graph(plain(two))["folders"] for f in d["files"] if f["name"].startswith("notes.md")]
    assert sorted(names) == ["notes.md (reader-rules)", "notes.md (writer-rules)"]


def test_a_notes_own_name_comes_before_an_uploads(two, tmp_path) -> None:  # noqa: F811
    upload(two, tmp_path, "storage-engine.md", "Something else")
    assert toolset.read_note(plain(two), "storage-engine")["rel_path"] == "decisions/storage-engine.md"


# A decision is called by the question he answered -----------------------------------------------------------------------------------

@pytest.mark.parametrize("text, title", [
    ("Which decimal point problem do you want fixed?", "Which decimal point problem do you want fixed?"),
    ("Adding, subtracting, multiplying and dividing already work as word commands. What's next?",
     "Adding, subtracting, multiplying and dividing already work as word commands. What's next?"),
    ("Plan stats-cli v1, task t1 (open question, not decided in the plan): what should `mathx stats` do when given an empty list of numbers "
     "(e.g. `main([\"stats\"])`)? I need the exact answer so I can write the test: exit code, exact stdout.",
     "What should `mathx stats` do when given an empty list of numbers (e.g. `main([\"stats\"])`)?"),
    ("The rows come from three places, and each of them has its own idea of what a date is, which made the last two tries fail on the same line. "
     "Which of them is right?", "Which of them is right?"),
    ("Tell me what an empty list prints", "Tell me what an empty list prints"),
    ("…", "A question an agent asked")])
def test_the_title_is_his_question_whole(text, title) -> None:
    assert titles.question_of(text) == title


OLD = """---
type: decision
status: accepted
created: "2026-12-27"
related: ["[[{plan}]]"]
shared_refs: []
project_refs: []
source: {source}
category: interface
---

# {title}

## Context

{context}

## Decision

{decision}

## Consequences

None.
"""


def older(w) -> dict[str, str]:
    """Decisions saved before commit 24a: one an agent asked for, one that was a choice in a plan, and one with no question."""
    notes = {
        "sqrt-negative": OLD.format(plan="storage-engine", source="human", title="What sqrt does with a negative number: Exit 1", decision="Exit 1",
                                    context="What should sqrt do with a negative number?\n\nAsked in [[decisions/storage-engine]]."),
        "interface-the-point": OLD.format(plan="storage-engine", source="claude", title="The decimal point fix is in the on-screen calculator: pressing `.` as…",
                                          decision="The decimal point fix is in the on-screen calculator: pressing `.` as the first button gives 0.",
                                          context="New in [[storage-engine]], approved on 2026-12-27. Asked: Which decimal point problem do you want fixed? Category: `interface`."),
        "interface-plain": OLD.format(plan="storage-engine", source="claude", title="floordiv returns `a // b`", decision="floordiv returns `a // b`",
                                      context="New in [[storage-engine]], approved on 2026-12-27. Category: `interface`.")}
    for name, text in notes.items():
        (w.alpha / f"decisions/{name}.md").write_text(text)
    (w.alpha / "concepts/uses.md").write_text("---\ntype: concept\nstatus: draft\ncreated: \"2026-12-27\"\nrelated: [\"[[sqrt-negative]]\"]\nshared_refs: []\n"
                                              "project_refs: []\nsource: human\n---\n\n# Uses\n\nSee [[decisions/interface-the-point]].\n")
    from test_waiting_list import git

    git(w.alpha_repo, "add", "vault")
    git(w.alpha_repo, "commit", "-qm", "older decisions")
    return notes


def test_older_decisions_get_their_question_and_every_link_still_works(two) -> None:  # noqa: F811
    """Break 4 target."""
    older(two)
    s = plain(two)
    names = sorted(p.name for p in (two.alpha / "decisions").glob("*.md"))
    broken = {(f.path, f.message) for f in lint.run(two.registry, "alpha")}
    found = titles.better(s)
    assert [(b.rel_path, b.now) for b in found] == [("decisions/interface-the-point.md", "Which decimal point problem do you want fixed?"),
                                                    ("decisions/sqrt-negative.md", "What should sqrt do with a negative number?")]
    before = {b.rel_path: (two.alpha / b.rel_path).read_text() for b in found}
    assert titles.better(s) == found, "looking changed something"
    with activity.mohamed():
        titles.save(s, found)
    assert sorted(p.name for p in (two.alpha / "decisions").glob("*.md")) == names, "a file was renamed, so links to it broke"
    for ref in ("[[sqrt-negative]]", "[[decisions/interface-the-point]]"):
        assert tools.resolve_ref(s, ref).rel_path in names or tools.resolve_ref(s, ref).rel_path.startswith("decisions/"), "a link to it broke"
    assert {b.rel_path for b in tools.backlinks(s, "decisions/interface-the-point")} == {"concepts/uses.md"}
    assert {(f.path, f.message) for f in lint.run(two.registry, "alpha")} <= broken
    note = (two.alpha / "decisions/sqrt-negative.md").read_text()
    assert "\n# What should sqrt do with a negative number?\n\nExit 1\n\n## Context" in note
    for rel, was in before.items():
        now = (two.alpha / rel).read_text()
        assert now[now.index("## Context"):] == was[was.index("## Context"):] and now.split("\n# ")[0] == was.split("\n# ")[0], "more than its title changed"
    assert titles.better(s) == []


def test_saving_titles_is_his(two) -> None:  # noqa: F811
    from daedalus.app import acts

    assert {"/titles", "/gotit"} <= set(acts.MOHAMEDS)


# What Claude read, in words ------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name, text, said", [
    ("src/calc.py", '"""The calculator\'s screen.\n\nMore."""\nX = 1\n', "Read a file: “The calculator's screen”"),
    ("tests/test_calc.py", '"""Every button of the calculator."""\n', "Read a test: “Every button of the calculator”"),
    ("src/rows.js", "// Sorts the rows he sees. Nothing else.\nconst a = 1;\n", "Read a file: “Sorts the rows he sees”"),
    ("pyproject.toml", '[project]\nname = "x"\ndescription = "A small calculator"\n', "Read a file: “A small calculator”"),
    ("docs/spread.md", "# spread\n\nPrints it.\n", "Read a file in the docs folder"),
    ("src/bare.py", "import os\n", "Read a file in the src folder"),
    ("tests/test_bare.py", "import os\n", "Read a test in the tests folder"),
    ("src/tech.py", '"""Wraps src/core/x.py::run() for the CLI."""\n', "Read a file in the src folder"),
    ("notes.txt", "x\n", "Read a file in the project's main folder")])
def test_a_step_says_what_the_file_says_it_is_or_names_its_folder(two, name, text, said) -> None:  # noqa: F811
    p = two.alpha_repo / name
    p.parent.mkdir(exist_ok=True)
    p.write_text(text)
    assert reading.line(plain(two), "code", name) == said


def test_no_step_says_read_something_more(two) -> None:  # noqa: F811
    """Break 5 target: new steps, and the ones already saved."""
    p = planning.begin(planning.ask("alpha", "A calculator").id)
    s = plain(two)
    old = ["src/scratch2/mathx.py: To see it", "src/scratch2/other.py: To see it", "tests/test_x.py: To see it",
           "alpha:decisions/storage-engine.md: To follow it", "alpha:decisions/x.md: To follow it", "alpha:logs/plan-x.md: To see why"]
    for full in old:
        planning.step(p.id, "claude", "read", describe.READ_BEFORE_24, full)
    planning.step(p.id, "claude", "read", reading.line(s, "note", "alpha:decisions/storage-engine.md"), "alpha:decisions/storage-engine.md: Again")
    got = planpage.talk(s, (10, 40))["steps"]
    assert not [x for x in got if "Read something more" in x["line"]], "a step says nothing about what was read"
    assert [x["line"] for x in got] == ["Read 2 files in the scratch2 folder", "Read a test in the tests folder", "Read 2 notes about past decisions",
                                        "Read a note about earlier work", got[-1]["line"]]
    assert got[-1]["line"].startswith("Read a note about past decisions: “"), got[-1]["line"]
    assert got[0]["full"] == "\n".join(old[:2]), "the panel lost which files they were"


@pytest.mark.parametrize("question, choice, line", [
    ("Is a trip saved per rider?", False, "Asked: “Is a trip saved per rider?”"),
    ("I read src/a.py::f(). Is a trip saved per rider?", False, "Asked: “Is a trip saved per rider?”"),
    ("Does src/a.py::f() win?", True, "Asked the orchestrator which way you'd want it"),
    ("Does src/a.py::f() win?", False, "Asked the orchestrator how something in the project works")])
def test_what_it_asked_is_said_as_far_as_its_plain(question, choice, line) -> None:
    assert describe.claude_asked(question, choice) == line


# A note that isn't there (24's live check) ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("ref", ["alpha:plans/turned-down-v1.md", "alpha:concepts/none.md", "alpha:plans", "shared:practices/none.md"])
def test_a_note_that_isnt_there_is_an_answer_and_no_fault(two, caplog, ref) -> None:  # noqa: F811
    from daedalus.terminal.agent import run_tool

    got = run_tool(plain(two), "read_note", f'{{"ref": "{ref}"}}')
    ok, text = got.ok, got.text
    assert not ok and "internal error" not in text and f"there's no note {ref}" in text, text
    assert ("was turned down, has no note" in text) == ref.startswith("alpha:plans/")
    assert not [r for r in caplog.records if r.levelname == "ERROR"], "it's logged as a fault"
