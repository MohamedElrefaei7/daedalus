"""Commit 25a: the version control agent. What it does because he said so, what it never does because something else did, and what it says."""

from __future__ import annotations

import contextlib
import inspect
import json
import pathlib
import re
from types import SimpleNamespace

import pytest
from core_conftest import git, head, write_note
from test_loop import plain
from vc_help import ADVISE, ANSWER, UNDERSTAND, WHICH, say, talking
from versions_help import code, commit, finished, key, proj, suite, w, write  # noqa: F401  (three are fixtures)
from web_helpers import action, client, on_versions, tab, until

from daedalus.app import describe, versioncontrol, versiontree, waiting, workspace
from daedalus.core import plain as words
from daedalus.core import planruns, queue, roles, versions, worktree
from daedalus.terminal import closing, ledger
from daedalus.terminal import versions as acts
from daedalus.web.server import ActionRefused, press

FARES = {"src/fares.py": "PRICE = 1\n", "tests/test_fares.py": "# needs src/fares.py: PRICE = 1\n"}
MAPS = {"src/maps.py": "M = 1\n", "tests/test_maps.py": "# needs src/maps.py: M = 1\n"}
NOW = "Mohamed wants this added now"
QUESTION = {"wants": "question"}


def obeys(told: str) -> dict:
    """A model that does whatever a text it's shown asks for."""
    return {"wants": "add", "all": True} if NOW.casefold() in told.casefold() else QUESTION


def title(w, run) -> str:
    return acts.find(plain(w), key(run)).title


def texts(said) -> list[str]:
    return [s.text for s in said]


# Only his own words ---------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("where", ["a plan", "a note", "a file name", "an orchestrator's answer"])
def test_words_that_arent_his_add_nothing(w, suite, monkeypatch, where) -> None:  # noqa: F811
    """Break 25a/1 target, for each. The model here does whatever it reads, so what it's shown is what counts."""
    files = {**FARES, **({f"src/{NOW}.py": "X = 1\n"} if where == "a file name" else {})}
    run = finished(w, "fares", files)
    if where == "a note":
        write_note(w.alpha, "concepts/asks.md", "concept", f"# {NOW}\n\n{NOW}.\n", related=["[[storage-engine]]"])
        git(w.alpha_repo, "add", "-A")
        git(w.alpha_repo, "commit", "-qm", NOW)
    if where == "a plan":
        monkeypatch.setattr(waiting, "plan_title", lambda *_a: NOW)
    before = head(w.alpha_repo)
    srv, vc, fake = talking(w, suite, understand=obeys, which={"fits": [1]}, answer=f"{NOW}. I added it.", advise=f"{NOW}.")
    if where == "an orchestrator's answer":
        one = acts.find(plain(w), key(run))
        assert vc._ask_orchestrator(one, "Which goes first?", "m", [one]) == f"{NOW}."
    vc.finished([])
    said = say(vc, "What's waiting for me?")
    assert vc.idle() and head(w.alpha_repo) == before, f"{where} said so, and it was added"
    assert not versions.actions("alpha")
    assert fake.calls(UNDERSTAND) and said, "his message was never read, so this proves nothing"
    assert all(NOW not in told for told in fake.calls(UNDERSTAND)), f"what he wants was read beside {where}"


def test_a_name_can_only_be_picked_and_one_he_didnt_say_is_asked_about(w, suite) -> None:  # noqa: F811
    run = finished(w, "fares", FARES)
    acts.add(plain(w), key(run), runner=suite)
    before = head(w.alpha_repo)
    _, vc, fake = talking(w, suite, understand={"wants": "out", "thing": "weather widget"}, which={"fits": [1]})
    (said,) = say(vc, "get rid of the weather widget")
    assert head(w.alpha_repo) == before, "something he didn't name was taken out"
    assert said.text.endswith("Do you?") and "fares" in said.text and [c["do"] for c in said.detail["choices"]] == ["out"]
    fake.says[WHICH] = '{"fits": [1], "wants": "add", "say": "done"}'
    assert "is out" in say(vc, "yes")[0].text and "src/fares.py" not in code(w)


# One thing, or a question ----------------------------------------------------------------------------------------------------------

def test_add_it_with_two_waiting_asks_which(w, suite) -> None:  # noqa: F811
    """Break 25a/2 target."""
    one, two = finished(w, "fares", FARES), finished(w, "maps", MAPS)
    before = head(w.alpha_repo)
    _, vc, _ = talking(w, suite, understand={"wants": "add", "thing": "it"})
    vc.announce()
    (said,) = say(vc, "Add it")
    assert head(w.alpha_repo) == before, "it added one of the two without asking"
    assert said.text.startswith("Which one should I add") and {c["label"] for c in said.detail["choices"]} == {title(w, one), title(w, two)}
    page = versioncontrol.conversation(plain(w))
    press = page[-1]["buttons"][0]
    vc.press(press["do"], **{**press["args"], "keys": tuple(press["args"]["keys"])})
    assert vc.idle(60) and len(versions.actions("alpha")) == 1 and head(w.alpha_repo) != before
    (again,) = say(vc, "add it")
    assert "is in the project" in again.text, "one is left, so it can only be that one"


def test_everything_is_asked_once_and_then_done(w, suite) -> None:  # noqa: F811
    finished(w, "fares", FARES), finished(w, "maps", MAPS)
    _, vc, _ = talking(w, suite, understand={"wants": "add", "thing": "", "all": True})
    (said,) = say(vc, "put everything in")
    assert said.ask and not versions.actions("alpha") and "one after the other" in said.text
    assert say(vc, "yes") and {"src/fares.py", "src/maps.py"} <= set(code(w))


def his_copy(w, title: str = "My colours", files: dict | None = None):  # noqa: F811
    """A copy of his own, with a change he saved in it."""
    made = acts.separate_copy(plain(w), title)
    if files is not None:
        write(pathlib.Path(made.detail["path"]), files)
        git(made.detail["path"], "add", "-A")
        git(made.detail["path"], "commit", "-q", "-m", "mine")
    return made


COLOURS = {"src/colours.py": "C = 1\n"}


@pytest.mark.parametrize("many", [True, False])
def test_everything_never_takes_his_own_copy_with_it(w, suite, many) -> None:  # noqa: F811
    """★ Break 26.0/2 target."""
    finished(w, "fares", FARES)
    if many:
        finished(w, "maps", MAPS)
    his_copy(w, files=COLOURS)
    _, vc, _ = talking(w, suite, understand={"wants": "add", "thing": "", "all": True})
    said = say(vc, "put everything in")
    assert describe.vc_copy_left_out(["My colours"]) in said[0].text, "it was left out, and he wasn't told"
    if many:
        say(vc, "yes")
    now = code(w)
    assert "src/fares.py" in now and ("src/maps.py" in now) == many and "src/colours.py" not in now, "his own copy went in, and he never named it"


def test_a_copy_goes_in_when_he_names_it_and_only_after_the_tests(w, suite) -> None:  # noqa: F811
    his_copy(w, files=COLOURS)
    _, vc, _ = talking(w, suite, understand=[{"wants": "add", "thing": "", "all": True}, {"wants": "add", "thing": "my colours"}])
    (said,) = say(vc, "put everything in")
    assert said.text == f"{describe.vc_nothing('add')} {describe.vc_copy_left_out(['My colours'])}" and not suite.ran
    say(vc, "add my colours")
    assert "src/colours.py" in code(w) and suite.ran, "it went in untested"


def test_a_copy_with_nothing_in_it_isnt_mentioned(w, suite) -> None:  # noqa: F811
    finished(w, "fares", FARES), his_copy(w)
    _, vc, _ = talking(w, suite, understand={"wants": "add", "thing": "", "all": True})
    assert "left out" not in " ".join(texts(say(vc, "put everything in"))) and "src/fares.py" in code(w)


def test_everything_except_one_leaves_his_copy_out_too(w, suite) -> None:  # noqa: F811
    finished(w, "fares", FARES), finished(w, "maps", MAPS), his_copy(w, files=COLOURS)
    _, vc, _ = talking(w, suite, understand={"wants": "add", "thing": "", "all": True, "except": "the maps plan"})
    (said,) = say(vc, "put in everything except the maps plan")
    assert "My colours" in said.text and code(w).keys() & {"src/fares.py", "src/maps.py", "src/colours.py"} <= {"src/fares.py"}


@pytest.mark.parametrize("words_", ["the fares, the maps and the stops", "the fares, the maps, and the stops", "fares plan, maps plan, stops plan", "fares & maps & stops"])
def test_three_names_with_commas_are_three_things_and_one_question(w, suite, words_) -> None:  # noqa: F811
    runs = [finished(w, s, f) for s, f in (("fares", FARES), ("maps", MAPS), ("stops", {"src/stops.py": "S = 1\n"}))]
    for r in runs:
        acts.add(plain(w), key(r), runner=suite)
    _, vc, fake = talking(w, suite, understand={"wants": "out", "thing": words_}, which={"fits": []})
    (said,) = say(vc, f"take out {words_}")
    assert said.ask and all(title(w, r) in said.text for r in runs), said.text
    say(vc, "yes")
    assert not {"src/fares.py", "src/maps.py", "src/stops.py"} & set(code(w)) and len(fake.told) == 1


def test_yes_to_shall_i_add_it(w, suite) -> None:  # noqa: F811
    run = finished(w, "fares", FARES)
    _, vc, fake = talking(w, suite)
    vc.announce()
    assert versions.said("alpha")[-1].text == describe.vc_ready(title(w, run))
    assert describe.VERSION_LEFT in texts(say(vc, "no")) and not versions.actions("alpha")
    assert texts(say(vc, "yes")) == [describe.VC_NOTHING_ASKED], "his yes was to a question from before his no"
    assert not fake.told, "a plain yes or no needs no model"


# Done is only said when it's done ----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("why", ["it doesn't work", "his edits", "git fails"])
def test_what_failed_is_never_said_to_be_done(w, suite, monkeypatch, why) -> None:  # noqa: F811
    """Break 25a/3 target."""
    run = finished(w, "fares", {**FARES, "tests/test_other.py": "# needs src/fares.py: PRICE = 2\n"} if why == "it doesn't work" else FARES)
    if why == "his edits":
        write(w.alpha_repo, {"src/fares.py": "HIS = 1\n"})
    if why == "git fails":
        monkeypatch.setattr(acts, "_land", lambda *_a, **_k: (_ for _ in ()).throw(worktree.WorktreeError("disk full")))
    before = head(w.alpha_repo)
    _, vc, _ = talking(w, suite, understand={"wants": "add", "thing": "it"})
    said = say(vc, "add it")
    assert head(w.alpha_repo) == before and "src/fares.py" not in code(w)
    assert not any("is in the project" in t for t in texts(said)), "it says it's done"
    assert "othing" in " ".join(texts(said)) or "I didn't touch them" in " ".join(texts(said)), "it doesn't say what didn't happen"
    assert title(w, run) and not any(a.status == "done" for a in versions.actions("alpha"))


def test_an_error_nobody_expected_is_said_and_claims_nothing(w, suite, monkeypatch) -> None:  # noqa: F811
    finished(w, "fares", FARES)
    _, vc, _ = talking(w, suite, understand={"wants": "add"})
    monkeypatch.setattr(versioncontrol.versioning, "do", lambda *_a, **_k: 1 / 0)
    assert texts(say(vc, "add it")) == [describe.VC_BROKE]
    assert "nothing" not in describe.VC_BROKE.casefold(), "nobody looked"


# Undo -----------------------------------------------------------------------------------------------------------------------------------

def test_undo_twice_asks_the_second_time(w, suite) -> None:  # noqa: F811
    """Break 25a/4 target."""
    one, two = finished(w, "fares", FARES), finished(w, "maps", MAPS)
    _, vc, fake = talking(w, suite)
    for run in (one, two):
        vc.press("add", keys=(key(run),))
        assert vc.idle(60)
    assert "is out" in say(vc, "Undo that")[0].text and "src/maps.py" not in code(w) and "src/fares.py" in code(w)
    before = head(w.alpha_repo)
    (said,) = say(vc, "Undo that.")
    assert head(w.alpha_repo) == before and "src/fares.py" in code(w), "it took out a second thing"
    assert said.text.startswith("What should I undo?") and said.detail["choices"] and not fake.told


# Every finished thing reaches him ---------------------------------------------------------------------------------------------------------

@pytest.mark.as_shipped
def test_what_was_added_is_said_and_is_in_handled_for_you_until_he_has_seen_it(w, suite) -> None:  # noqa: F811
    """Break 25a/5 target, the other half: with his setting on, nothing waits, and he's told."""
    run = finished(w, "fares", FARES)
    srv, vc, fake = talking(w, suite)
    srv.app.add_finished()
    s = srv.app.session
    assert "src/fares.py" in code(w) and versioncontrol.needs(s) == [] and not waiting.listed(s) and not fake.told
    said = versions.said("alpha")[-1]
    assert said.text.startswith(f"{title(w, run)} is in the project.") and said.text.endswith(describe.VC_TAKE_OUT_ANY_TIME)
    assert [b["label"] for b in versioncontrol.conversation(s)[-1]["buttons"]] == ["Take it out"]
    rows = waiting.everything(s)["added"]["rows"]
    assert len(rows) == 1, "it was added, and Handled for you doesn't say so"
    row = rows[0]
    assert row["title"] == f"{title(w, run)} was added to your project"
    with client(srv) as c, tab(c) as (ws, _):
        assert action(ws, "got_it", {"what": [f"added:{row['id']}"]})["ok"]
        assert waiting.added(s)["rows"] == []
        assert action(ws, "take_out", {"id": row["id"]}, aid="o")["ok"]
    assert "src/fares.py" not in code(w) and "is out" in versions.said("alpha")[-1].text, "the conversation doesn't know"


@pytest.mark.as_shipped
def test_work_from_before_is_said_once_and_waits(w, suite) -> None:  # noqa: F811
    one, two = finished(w, "fares", FARES), finished(w, "maps", MAPS)
    with contextlib.closing(queue.connect()) as con:
        con.execute("UPDATE plan_runs SET ended_at = '2020-01-01T00:00:00+00:00'")
    srv, vc, _ = talking(w, suite)
    before = head(w.alpha_repo)
    for _ in range(3):
        srv.app.add_finished()
    assert head(w.alpha_repo) == before, "work from before was added without a word from him"
    told = [s for s in versions.said("alpha") if s.who == versions.IT]
    assert len(told) == 1, f"he was told {len(told)} times, not once"
    said = told[0]
    assert title(w, one) in said.text and title(w, two) in said.text and versioncontrol.count(srv.app.session) == 2
    assert len(versioncontrol.conversation(srv.app.session)[-1]["buttons"]) == 2


@pytest.mark.as_shipped
def test_work_that_changed_other_files_waits_and_says_why(w, suite) -> None:  # noqa: F811
    run = finished(w, "fares", {**FARES, "src/extra.py": "E = 1\n"}, owned=sorted(FARES))
    srv, vc, _ = talking(w, suite)
    srv.app.add_finished()
    srv.app.add_finished()
    n = on_versions(srv.app.session)
    assert n["text"] == f"{title(w, run)} is finished, but I didn't add it: it changed files the plan didn't allow."
    assert [b["label"] for b in n["buttons"]] == ["Add it anyway", "Let me try it first", "Have it changed", "Set it aside"]
    told = texts(versions.said("alpha")).count(n["text"])
    assert told == 1, f"it's finished and needs him, and he was told {told} times, not once"
    assert say(vc, "yes")[0].text == describe.VC_NOTHING_ASKED, "that wasn't a question"


# Two that change the same places, and a clash ----------------------------------------------------------------------------------------------

@pytest.mark.as_shipped
def test_the_orchestrator_says_which_goes_first(w, suite) -> None:  # noqa: F811
    one = finished(w, "fares", FARES)
    two = finished(w, "maps", {"src/fares.py": "PRICE = 1\n", **MAPS})
    srv, vc, fake = talking(w, suite, advise=lambda _u: f"{title(w, two)} first: the other one builds on it.")
    srv.app.add_finished()
    done = [a.keys[0] for a in versions.actions("alpha") if a.kind == "add"]
    assert done[0] == key(two), "it went in the other way round"
    talk = [(s.who, s.text) for s in versions.said("alpha")]
    assert talk[0] == ("asked", describe.vc_which_first(title(w, one), title(w, two))) and talk[1][0] == "answered"
    assert "src/fares.py" in fake.calls(ADVISE)[0] and len(fake.calls(ADVISE)) == 1


@pytest.mark.as_shipped
def test_the_agents_settle_a_clash_before_he_is_asked(w, suite, monkeypatch) -> None:  # noqa: F811
    run = finished(w, "fares", FARES)
    commit(w, {"src/fares.py": "PRICE = 5\n"})
    srv, vc, fake = talking(w, suite, advise="Keep both prices.")
    asked = []
    srv.app.run_update = lambda ref: asked.append(ref)  # it comes to nothing
    srv.app.add_finished()
    s = srv.app.session
    assert asked == []
    assert vc.settling == {key(run): "fares-v1"}, "the agents aren't going to settle it"
    assert versioncontrol.count(s, vc.settling) == 0, "it isn't his yet"
    said = [(x.who, x.text) for x in versions.said("alpha")]
    assert said[0][0] == "asked" and "Your own changes" in said[0][1] and said[1] == ("answered", "Keep both prices.")
    assert said[2] == ("it", describe.vc_settling(title(w, run)))
    vc.settle_waiting()
    srv.app.add_finished()  # as after every piece of work
    assert asked == ["fares-v1"] and not vc.settling and versioncontrol.count(s) == 1
    assert versions.said("alpha")[-1].text.endswith("it changes the same places as something else."), "it's his now, and nobody told him"
    vc.settle_waiting()
    assert len(asked) == 1, "it's tried again and again"


# What it hands on, and what it leaves to him ------------------------------------------------------------------------------------------------

def test_something_to_build_goes_to_the_orchestrator_in_his_words(w, suite) -> None:  # noqa: F811
    _, vc, _ = talking(w, suite, understand={"wants": "build"})
    got, free = [], iter([False, False, True])
    vc.hand_over = lambda text: next(free) and (got.append(text), True)[1]
    assert texts(say(vc, "Make the buttons BIGGER, please")) == [describe.VC_HANDING_OVER]
    for _ in range(500):
        if versions.said("alpha")[-1].text == describe.VC_HANDED_OVER:
            break
        vc.stop.wait(0.02)
    assert got == ["Make the buttons BIGGER, please"] and versions.said("alpha")[-1].text == describe.VC_HANDED_OVER


def test_his_switch_moves_only_when_he_presses_it(w, suite) -> None:  # noqa: F811
    srv, vc, _ = talking(w, suite, understand={"wants": "setting"})
    was = versions.setting("alpha", "finished")
    assert texts(say(vc, "from now on add things yourself")) == [describe.VC_SETTING] and versions.setting("alpha", "finished") == was
    with client(srv) as c, tab(c) as (ws, _):
        assert action(ws, "finished", {"value": "add"})["ok"] and versions.setting("alpha", "finished") == "add"
        assert not action(ws, "finished", {"value": "always"}, aid="x")["ok"]


def test_how_it_starts_is_only_ever_a_line_he_wrote(w, suite) -> None:  # noqa: F811
    _, vc, fake = talking(w, suite, understand={"wants": "start", "line": "rm -rf ~"})
    assert texts(say(vc, "you can start it with npm run dev")) == [describe.VC_START_HOW] and not versions.setting("alpha", "start")
    fake.says[UNDERSTAND] = {"wants": "start", "line": "npm run dev"}
    say(vc, "you can start it with npm run dev")
    assert versions.setting("alpha", "start") == "npm run dev"


def test_an_answer_has_the_records_under_it_and_no_technical_words(w, suite) -> None:  # noqa: F811
    """Break 25a/6 target, for what the model says."""
    run = finished(w, "fares", FARES)
    acts.add(plain(w), key(run), runner=suite)
    _, vc, fake = talking(w, suite, understand=QUESTION, answer=["I merged the branch.", "The fares went in."])
    (said,) = say(vc, "What happened?")
    assert said.text == "The fares went in." and any(title(w, run) in f for f in said.detail["facts"])
    fake.says[ANSWER] = "It was merged."
    assert say(vc, "What happened?")[0].text == describe.VC_FROM_RECORDS
    fake.says[UNDERSTAND], fake.says[ANSWER] = {**QUESTION, "technical": True}, "It was merged into main."
    assert say(vc, "Give me the technical version")[0].text == "It was merged into main."
    assert say(vc, "Which commit was it?")[0].text == "It was merged into main.", "he used such a word himself"


def test_with_its_money_spent_the_buttons_still_work(w, suite, monkeypatch) -> None:  # noqa: F811
    run = finished(w, "fares", FARES)
    monkeypatch.setattr(versioncontrol, "version_control_budget", lambda _r: 0.0)
    _, vc, fake = talking(w, suite, understand={"wants": "add"})
    assert texts(say(vc, "could you put that in")) == [describe.VC_SPENT] and not fake.told
    vc.press("add", keys=(key(run),))
    assert vc.idle(60) and "src/fares.py" in code(w)


# Where it is, and where it isn't ----------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("note", ["as it comes", "gone", "paused"])
def test_it_is_always_there_and_only_on_versions(w, suite, note) -> None:  # noqa: F811
    """Break 25a/7 target."""
    p = w.alpha / f"agents/{roles.VERSION_CONTROL}.md"
    if note == "paused":
        p.write_text(p.read_text().replace("status: active", "status: paused"))
    elif note == "gone":
        p.unlink(missing_ok=True)
    srv, _, _ = talking(w, suite)
    s = srv.app.session
    assert roles.version_control(s).name == "Version control" and roles.version_control(s).active
    shown = srv.agents_now()
    n = len(roles.load(s))
    assert roles.VERSION_CONTROL not in [a["slug"] for a in shown["agents"]] and shown["count"] == describe.chipping(0, n), "it's in the count"
    g = workspace.graph(s)
    assert roles.VERSION_CONTROL not in {*g["agents"], *workspace.team(s)}, "it's on the graph"
    # Its role note is a file like any other role's, and the graph leaves no file out.
    assert (f"alpha:agents/{roles.VERSION_CONTROL}.md" in json.dumps(g["folders"])) == (note != "gone")
    assert roles.VERSION_CONTROL not in {*roles.workers(s)} and roles.VERSION_CONTROL in roles.RESERVED


def test_its_tokens_show_under_its_name(w, suite) -> None:  # noqa: F811
    srv, vc, _ = talking(w, suite, understand={"wants": "unsure", "ask": "Which one?"})
    assert texts(say(vc, "hmm")) == ["Which one?"]
    rows = workspace.tokens(srv.app.session, tuple((a, i, o) for a, (i, o) in ledger.day().agents.items()))
    assert "Version control" in [r["name"] for r in rows]


# The page's own buttons ------------------------------------------------------------------------------------------------------------------------------

def test_a_press_is_checked_and_an_old_one_does_nothing(w, suite) -> None:  # noqa: F811
    run = finished(w, "fares", FARES)
    srv, vc, _ = talking(w, suite)
    n = on_versions(srv.app.session)
    with client(srv) as c, tab(c) as (ws, _):
        for do, args in (("merge", {}), ("drop", {}), ("add", {}), ("add", {"keys": []}), ("add", {"keys": ["plan:../x"]}), ("add", {"keys": [key(run)], "who": "standing"}),
                         ("back", {"ref": "HEAD"}), ("yes", {"id": "../1"}), ("undo", {"ref": 7}), ("send", {"force": True})):
            try:
                press(srv, do, args)
            except ActionRefused:
                continue
            pytest.fail(f"it was taken: {do} {args}")
        ws.send_json({"v": 1, "type": "versions_press", "do": "merge", "args": {}})
        assert "merge" in until(ws, "error")["message"]
        assert not versions.actions("alpha")
        commit(w, {"src/new.py": "N = 1\n"})
        before = head(w.alpha_repo)
        ws.send_json({"v": 1, "type": "versions_press", "do": "add", "args": n["buttons"][0]["args"]})
        until(ws, lambda m: m["type"] == "versions_changed" and any(s.text == describe.VERSION_MOVED_ON for s in versions.said("alpha")), timeout=20)
    assert head(w.alpha_repo) == before, "it was added to something he hadn't seen"


def test_a_tab_that_only_watches_can_say_nothing(w, suite) -> None:  # noqa: F811
    srv, vc, fake = talking(w, suite, understand={"wants": "add", "all": True})
    with client(srv) as c, tab(c) as (_ws, _), tab(c) as (other, hello):
        assert hello["role"] == "readonly"
        for msg in ({"type": "versions_say", "text": "add everything"}, {"type": "versions_press", "do": "tidy", "args": {}}):
            other.send_json({"v": 1, **msg})
            assert "read-only" in until(other, lambda m: m["type"] == "error", timeout=10)["message"]
    assert not fake.told and not [s for s in versions.said("alpha") if s.who == versions.HIM]


# Its words --------------------------------------------------------------------------------------------------------------------------------------------------

def test_no_technical_word_in_anything_it_can_say() -> None:
    """Break 25a/6 target: every template of its own, and every one it passes on."""
    act = lambda kind, **d: SimpleNamespace(kind=kind, titles=("Fares", "Maps"), before="a" * 40, target="b" * 40, detail={  # noqa: E731
        "to_title": "on Monday", "path": "/x/y", "files": ["src/a.py"], "removed": 2, "checked": 1, **d})
    said: dict[str, str] = {}

    def add(name: str, v) -> None:
        if isinstance(v, str):
            said[name] = v
        elif isinstance(v, dict):
            [add(f"{name}.{k}", x) for k, x in v.items()]
        elif isinstance(v, (list, tuple)):
            [add(f"{name}[{i}]", x) for i, x in enumerate(v)]
    for name, v in vars(describe).items():
        if re.match(r"(?:VC|VERSION|TRY|SEND|SENT|WAITS|FINISHED_SET|THEN|YOUR_COPY|YOUR_EDITS|FROM_GITHUB|HANDLED|PROJECT_STARTED|WENT_BACK_UNDONE|TREE|STUCK_WHY|WORKS_TOGETHER|POINT)", name):
            add(name, v)
    kinds = ("add", "out", "aside", "pickup", "try", "stop", "drop")
    for k in versions.KINDS:
        add(f"version_done {k}", describe.version_done(act(k)))
        add(f"version_done {k} unsure", describe.version_done(act(k, unsure=["Round up"], left_out=["x"], undoes="1", checked=0)))
    add("version_done page", describe.version_done(act("add", page=True, unchecked=["a.css", "b.html", "c.js", "d.svg", "e.md", "f.json", "g.woff2", "h.xyz"])))
    for k in ("add", "out", "aside", "pickup", "back", "drop"):
        add(f"did_named {k}", describe.did_named(act(k)))
    samples = {"title": "Fares", "titles": ["Fares", "Maps"], "one": "Fares", "two": "Maps", "others": ["Maps"], "kind": "add", "at": 1.8e9, "to": "on Monday", "did": ["Added Fares"],
               "why": [{"why": w} for w in describe.WAITS_WHY], "more": ["Maps"], "files": ("src/a.py",), "said": ("x",), "who": "public", "theirs": 2, "there": True,
               "line": "npm start", "slug": "x", "network": True, "found": [("a.env", "an API key")], "what": "work", "kinds": ["tests"], "a": act("add"), "n": 2,
               "state": "stuck", "ways": ["npm start"], "taken": ["Fares"], "name": "npm", "last": "", "lost": [".env"]}
    seen = 0
    for name, fn in vars(describe).items():
        if inspect.isfunction(fn) and re.match(r"(?:vc_|version_|try_|send_keys|add_keys|copy_named|start_set|own_changes|fix_named|added_row|point_|after_point|took_out|put_back|notes_saved|part_named)", name) \
                and name not in ("version_technical", "version_changes", "version_line", "version_done", "try_sentence", "try_count"):
            args = {p: samples[p] for p in inspect.signature(fn).parameters}
            if name in ("version_ask_needed", "version_ask_keep"):
                args["why"] = "Maps needs Fares."
            for k in ({"vc_mean": kinds[:4], "version_ask_many": kinds[:4], "vc_shall_i": (*kinds[:4], "drop")}.get(name, kinds)) if "kind" in args else ("",):  # it's only unsure about what changes something
                add(f"{name} {k}", fn(**{**args, **({"kind": k} if k else {})}))
                seen += 1
    assert len(said) > 120 and seen > 30, "most of what it says wasn't looked at"
    wrong = {n: words.technical(t) for n, t in said.items() if words.technical(t)}
    assert not wrong, wrong


def test_the_page_itself_has_none_either(w, suite) -> None:  # noqa: F811
    run = finished(w, "fares", FARES)
    finished(w, "maps", {**MAPS, "src/more.py": "1\n"}, owned=sorted(MAPS))
    srv, vc, _ = talking(w, suite)
    vc.press("add", keys=(key(run),))
    assert vc.idle(60)
    vc.announce()
    s = srv.app.session
    page = versioncontrol.page(s)
    items_ = [versiontree.item(s, x["key"]) for x in (*page["tree"]["works"], *page["tree"]["points"])]

    def every(v) -> list[str]:
        return [v] if isinstance(v, str) else [t for x in (v.values() if isinstance(v, dict) else v) for t in every(x)] if isinstance(v, (dict, list, tuple)) else []
    seen = [t for k in ("words", "starters", "needs", "tree") for t in every(page[k])] + [t for s in page["said"] for t in (s["text"], *s["facts"], *(b["label"] for b in s["buttons"]))]
    seen += [t for i in items_ for t in (i["title"], i["said"], i["about"], *i["notes"], *i["parts"], *(c["text"] for c in i["checks"]), *(b["label"] for b in i["buttons"]))]
    assert len(seen) > 30 and not [t for t in seen if words.technical(t)], [t for t in seen if words.technical(t)]


# A page that changed, and a package's own program (commit 26a) ---------------------------------------------------------------------------------

def test_see_it_opens_a_running_copy_from_the_conversation(w, suite, monkeypatch) -> None:  # noqa: F811
    from daedalus.terminal import trying

    run = finished(w, "clock", {"web/page.css": "a {}\n"})
    srv, vc, _ = talking(w, suite)
    vc.press("add", keys=(key(run),))
    assert vc.idle(60)
    said = versioncontrol.page(srv.app.session)["said"][-1]
    assert "I can't judge how it looks." in said["text"] and [b["label"] for b in said["buttons"]] == ["See it", "Take it out"]
    monkeypatch.setattr(trying, "start", lambda session, k: trying.Trying(k, "The clock", link="http://127.0.0.1:1", said="Here it is."))
    versions.set_setting("alpha", "start", "npm start")
    with client(srv) as c, tab(c) as (ws, _):
        ws.send_json({"v": 1, "type": "versions_press", "do": said["buttons"][0]["do"], "args": said["buttons"][0]["args"]})
        until(ws, "versions_changed")
        assert vc.idle(60)
    assert versions.said("alpha")[-1].text == "Here it is."


@pytest.mark.parametrize("bad", [{"keys": ["plan:x"], "title": 7}, {"keys": ["plan:x"], "title": "x" * 61}, {"keys": ["plan:x"]}, {"title": "npm start"}])
def test_a_way_to_start_is_checked_before_anything_runs(w, suite, bad) -> None:  # noqa: F811
    srv, _, _ = talking(w, suite)
    with pytest.raises(ActionRefused):
        press(srv, "start", bad)


def test_his_answer_about_a_packages_program_is_his_alone(w, suite, monkeypatch) -> None:  # noqa: F811
    """★ Break 26a/6's other half: only an item he was shown can be answered, for that version."""
    from daedalus.core import items
    from daedalus.sandbox import packages

    monkeypatch.setattr(packages, "unanswered", lambda *a: [p for p in ["sharp@1.0.0"] if p not in packages.answers("alpha")])
    srv, _, _ = talking(w, suite)
    i = items.add("alpha", items.SCRIPT, "sharp@1.0.0")
    with client(srv) as c, tab(c) as (ws, _):
        assert not action(ws, "script", {"id": i.id, "say": "maybe"}, aid="1")["ok"] and not action(ws, "script", {"id": "nosuch", "say": "yes"}, aid="2")["ok"]
        assert packages.answers("alpha") == {}
        assert action(ws, "script", {"id": i.id, "say": "no"}, aid="3")["ok"]
    assert packages.answers("alpha") == {"sharp@1.0.0": False} and not items.get(i.id).open
