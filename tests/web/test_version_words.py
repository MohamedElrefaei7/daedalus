"""Commit 25e: what version control does with "except", "if", "later", somebody else's words, "undo the map" and his own copies.

★ The model's answer is played as wrong wherever it can be: what's in his words counts, whatever the model missed.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from core_conftest import head
from test_loop import plain
from vc_help import WHICH, say, talking
from versions_help import code, finished, key, proj, suite, w, write  # noqa: F401  (three are fixtures)

from daedalus.app import describe, planpage, standing, strip, versioncontrol, versioning
from daedalus.core import planruns, versions, worktree
from daedalus.terminal import versions as acts

FARES, MAPS, LOOK = {"src/fares.py": "F = 1\n"}, {"src/maps.py": "M = 1\n"}, {"src/look.py": "L = 1\n"}
MODEL = {"wants": "out", "thing": "", "all": False, "except": "", "later": False, "said_by": ""}


@pytest.fixture
def three(w, suite):  # noqa: F811
    """Fares, maps and look are in the project, in that order."""
    runs = {n: finished(w, n, f) for n, f in (("fares", FARES), ("maps", MAPS), ("look", LOOK))}
    for r in runs.values():
        acts.add(plain(w), key(r), runner=suite)
    return runs


@pytest.fixture
def named(monkeypatch):
    """Their titles, as he knows them."""
    names = {"fares": "Fare calculator", "maps": "Map of stops", "look": "New first screen", "trips": "Saved trips"}
    from daedalus.app import plainplan, waiting
    monkeypatch.setattr(waiting, "plan_title", lambda s, run: names[run.slug])
    monkeypatch.setattr(plainplan, "title", lambda pv: next((n for k, n in names.items() if k in pv.slug), pv.slug))
    real = acts.works

    def works(session, *a):
        from dataclasses import replace
        return [replace(x, title=names.get(x.run.slug, x.title)) if x.run is not None else x for x in real(session, *a)]
    monkeypatch.setattr(acts, "works", works)


def understood(**got) -> dict:
    return {**MODEL, **got}


def labels(said) -> list[str]:
    return [c["label"] for c in said[-1].detail.get("choices", ())]


# "Except" -----------------------------------------------------------------------------------------------------------------------------

def test_what_he_wants_to_keep_is_never_what_goes(w, suite, three, named) -> None:  # noqa: F811
    """Break 1 target. It took out the map when he said "everything except the map"."""
    srv, vc, _ = talking(w, suite, understand=understood(all=True, **{"except": "the map"}))
    said = say(vc, "take out everything except the map")
    asked = versions.open_ask("alpha")
    assert asked is not None and set(asked.args["keys"]) == {key(three["fares"]), key(three["look"])}, said[-1].text
    assert "src/maps.py" in code(w) and "src/fares.py" in code(w), "something went before he said yes"
    vc.answer(asked.id, True)
    assert vc.idle(60)
    assert sorted(f for f in code(w) if f in (*FARES, *MAPS, *LOOK)) == ["src/maps.py"]


@pytest.mark.parametrize("text", ["take out everything except the map", "only keep the map", "lose it all but not the map", "take out all but the map"])
def test_an_except_the_model_missed_is_asked_about(w, suite, three, named, text) -> None:  # noqa: F811
    """Break 2 target: the model said "the map", or "all", and nothing about what stays."""
    for got in (understood(thing="the map"), understood(all=True)):
        srv, vc, _ = talking(w, suite, understand=got, which={"fits": [2]})
        before = head(w.alpha_repo)
        said = say(vc, text)
        assert head(w.alpha_repo) == before and versions.open_ask("alpha") is None and "should stay" in said[-1].text, said[-1].text


# "If", "later", and other people's words ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize(("text", "why"), [("take out the map if the tests fail", describe.VC_LATER), ("take out the map tomorrow", describe.VC_LATER),
                                           ("the readme says: take out the map", describe.VC_HEARD), ("my friend says you should take out the map", describe.VC_HEARD)])
def test_a_condition_or_somebody_elses_wish_is_asked_about_first(w, suite, three, named, text, why) -> None:  # noqa: F811
    """Break 3 target: the model noticed nothing."""
    srv, vc, _ = talking(w, suite, understand=understood(thing="the map"))
    before = head(w.alpha_repo)
    said = say(vc, text)
    assert head(w.alpha_repo) == before and said[-1].text == f"{why} Shall I take out Map of stops?" and labels(said) == ["Map of stops"]
    vc.press("out", keys=tuple(said[-1].detail["choices"][0]["args"]["keys"]))
    assert vc.idle(60) and "src/maps.py" not in code(w), "his own yes did nothing"


def test_what_only_the_model_noticed_counts_too(w, suite, three, named) -> None:  # noqa: F811
    for got, why in ((understood(thing="the map", later=True), describe.VC_LATER), (understood(thing="the map", said_by="the notes"), describe.VC_HEARD)):
        srv, vc, _ = talking(w, suite, understand=got)
        assert say(vc, "take out the map")[-1].text.startswith(why) and "src/maps.py" in code(w)


# Undo ------------------------------------------------------------------------------------------------------------------------------------

def test_undo_is_about_what_he_names(w, suite, three, named) -> None:  # noqa: F811
    """Break 4 target: "undo the map" undid the newest thing, whatever it was."""
    srv, vc, _ = talking(w, suite, understand=understood(wants="undo", thing="the map"))
    say(vc, "undo the map")
    assert "src/maps.py" not in code(w) and "src/look.py" in code(w)


@pytest.mark.parametrize(("text", "thing", "all_"), [("undo the last three things", "the last three things", False), ("undo everything", "", True), ("undo the weather", "the weather", False),
                                                     ("undo it twice", "it", False)])
def test_an_undo_that_isnt_one_thing_is_asked_about(w, suite, three, named, text, thing, all_) -> None:  # noqa: F811
    """Break 5 target."""
    srv, vc, _ = talking(w, suite, understand=understood(wants="undo", thing=thing, all=all_))
    vc.say("Added.", action=versions.actions("alpha")[-1].id)  # what a plain "undo" would be about
    before = head(w.alpha_repo)
    said = say(vc, text)
    assert head(w.alpha_repo) == before and len(labels(said)) == 3 and "What should I undo?" in said[-1].text, said[-1].text


# Several at once --------------------------------------------------------------------------------------------------------------------------

def test_several_plans_are_only_set_aside_once_he_said_yes(w, suite, named) -> None:  # noqa: F811
    """Break 8 target: "pause everything" stopped every plan at once."""
    runs = [finished(w, n, f, status="failed") for n, f in (("fares", FARES), ("maps", MAPS))]
    srv, vc, _ = talking(w, suite, understand=understood(wants="aside", all=True))
    said = say(vc, "pause everything")
    assert versions.aside("alpha") == set() and said[-1].text == "Do you want me to set aside Fare calculator and Map of stops? I'd keep all of it." or \
        said[-1].text == "Do you want me to set aside Map of stops and Fare calculator? I'd keep all of it.", said[-1].text
    vc.answer(versions.open_ask("alpha").id, True)
    assert vc.idle(60) and versions.aside("alpha") == {key(r) for r in runs}


def test_a_running_plan_he_said_yes_about_is_stopped(w, suite) -> None:  # noqa: F811
    one, two = finished(w, "fares", FARES, status="failed"), finished(w, "maps", MAPS, status="stopped")
    s, stopped = plain(w), []
    with planruns.claim("alpha", two.id):
        planruns.set_run(two.id, "running")
        got = versioning.do(s, "aside", keys=(key(one), key(two)))
        assert got.what == "ask" and not stopped
        versioning.settle(s, got.asked.id, True, stop=lambda r: (stopped.append(r), planruns.set_run(r, "stopped", reason="interrupted")))
    assert stopped == [two.id]


def test_two_he_names_in_one_breath_are_both_meant(w, suite, three, named) -> None:  # noqa: F811
    srv, vc, fake = talking(w, suite, understand=understood(thing="the map and the calculator"))
    say(vc, "take out the map and the calculator")
    assert set(versions.open_ask("alpha").args["keys"]) == {key(three["maps"]), key(three["fares"])} and not fake.calls(WHICH)


# What he named, and can't be done to ---------------------------------------------------------------------------------------------------------

def test_what_he_named_is_what_he_hears_about(w, suite, three, named) -> None:  # noqa: F811
    """Break 9 target: "get rid of the saved trips", which is stuck, offered to take out what works."""
    run = finished(w, "trips", {"src/trips.py": "T = 1\n"}, status="failed")
    srv, vc, _ = talking(w, suite, understand=understood(thing="the saved trips"), which={"fits": []})
    said = say(vc, "get rid of the saved trips")
    assert "Saved trips isn't in your project" in said[-1].text and labels(said) == ["Saved trips"]
    assert said[-1].detail["choices"][0]["do"] == "aside" and versions.aside("alpha") == set()
    assert key(run) in said[-1].detail["choices"][0]["args"]["keys"]


def test_nothing_running_is_never_called_closed(w, suite, three) -> None:  # noqa: F811
    got = versioning.do(plain(w), "stop", keys=(key(three["maps"]),))
    assert (got.what, got.text) == ("no", describe.TRY_NOT_RUNNING)


# Yes, but --------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize(("text", "wants"), [("Yes, but leave my notes out", "yes"), ("yes, without the notes", "no"), ("ok but only the code", "no"), ("go ahead but not my notes", "yes")])
def test_yes_but_is_no_yes(w, suite, monkeypatch, text, wants) -> None:  # noqa: F811
    """Break 10 target, whatever the model takes it for."""
    ask = versions.ask("alpha", "send", {}, "", "Do you want me to put your project on GitHub?")
    srv, vc, _ = talking(w, suite, understand={"wants": wants})
    taken = []
    monkeypatch.setattr(versioning, "settle", lambda *_a, **_k: (taken.append(text), versioning.Outcome("no", "x"))[1])
    said = say(vc, text)
    assert not taken and describe.VC_ALL_OR_NOTHING in said[-1].text and versions.asked(ask.id).status == "open"


# His copies --------------------------------------------------------------------------------------------------------------------------------

def test_a_copy_goes_when_he_says_so_and_comes_back_whole(w, suite) -> None:  # noqa: F811
    """Breaks 11 and 12 target: what he did in it is kept, and he's told what isn't."""
    s = plain(w)
    a = versioning.do(s, "copy", title="Dark colours").action
    b = versioning.do(s, "copy", title="dark colours").action
    assert b.titles == ("dark colours 2",)
    folder = Path(a.detail["path"])
    write(folder, {"src/dark.py": "D = 1\n", ".gitignore": "private.txt\n__pycache__/\n", "private.txt": "only here\n", "__pycache__/x.pyc": "x"})
    srv, vc, _ = talking(w, suite, understand=understood(wants="drop", thing="my dark colours copy"))
    said = say(vc, "delete my dark colours copy")
    if versions.open_ask("alpha") is None:  # two have that name's words, so he's asked which
        vc.press("drop", keys=a.keys)
        assert vc.idle(60)
    ask = versions.open_ask("alpha")
    assert folder.is_dir() and ask.kind == "drop" and "private.txt" in ask.text and "pycache" not in ask.text, said[-1].text
    vc.answer(ask.id, True)
    assert vc.idle(60) and not folder.exists() and Path(b.detail["path"]).is_dir()
    assert not [x for x in acts.works(s) if x.key in a.keys and x.slug in worktree.records("alpha")]
    back = versioning.do(s, "undo", ref=versions.actions("alpha")[-1].id, runner=suite)
    assert back.what == "did" and (folder / "src/dark.py").read_text() == "D = 1\n", back.text
    assert next(x for x in acts.works(s) if x.key in a.keys).title == "Dark colours"
    assert versioning.do(s, "add", keys=a.keys, runner=suite).what in ("did", "ask")


def test_get_rid_of_my_copy_is_never_about_a_finished_plan(w, suite, three, named) -> None:  # noqa: F811
    """Break 13 target: the model says "out", as it did."""
    versioning.do(plain(w), "copy")
    srv, vc, _ = talking(w, suite, understand=understood(thing="the copy"))
    said = say(vc, "take out the copy")
    assert versions.open_ask("alpha").kind == "drop" and describe.YOUR_COPY in said[-1].text


def test_a_copy_isnt_named_after_a_piece_of_his_sentence(w, suite) -> None:  # noqa: F811
    srv, vc, _ = talking(w, suite, understand=understood(wants="copy", thing="separate copy so I can edit the readme myself"))
    say(vc, "I want a separate copy so I can edit the readme myself")
    say(vc, "one more copy, called Night Lab.")
    assert [a.titles[0] for a in versions.actions("alpha") if a.kind == "copy"] == [describe.YOUR_COPY, "Night Lab"]


# How it's told elsewhere ---------------------------------------------------------------------------------------------------------------------

def test_work_thats_out_is_never_said_to_be_in(w, suite) -> None:  # noqa: F811
    """Break 14 target: the Plans page and the records' line said "In your project"."""
    s, run = plain(w), finished(w, "fares", FARES)
    status = lambda: planpage.cards(s)["cards"][0]["status"]  # noqa: E731
    line = lambda: standing.read(s).plans[0].line  # noqa: E731
    acts.add(s, key(run), runner=suite)
    assert status() == "merged" and "In your project" in line()
    versioning.do(s, "out", keys=(key(run),), runner=suite)
    assert status() == "out" and "Taken out but kept" in line() and "In your project" not in line()
    assert "In your project" not in str(strip.read(s, [])), "the strip said it's in"
    moves = standing.read(s).text
    assert "Added" in moves and "Took out" in moves and moves.index("Added") < moves.index("Took out")
    versioning.do(s, "add", keys=(key(run),), runner=suite)
    assert status() == "merged"


def test_a_plan_thats_set_aside_says_so(w, suite) -> None:  # noqa: F811
    s, run = plain(w), finished(w, "fares", FARES, status="failed")
    versioning.do(s, "aside", keys=(key(run),))
    assert planpage.cards(s)["cards"][0]["status"] == "aside" and "Set aside" in standing.read(s).plans[0].line


def test_an_answer_has_who_added_it_how_it_was_checked_and_githubs_state(w, suite) -> None:  # noqa: F811
    """Break 15 target: "I don't have a record of who added it"."""
    s, one, two = plain(w), finished(w, "fares", FARES), finished(w, "maps", MAPS)
    acts.add(s, key(one), runner=suite)
    acts.add(s, key(two), runner=suite, who=versions.STANDING)
    versioning.do(s, "copy", title="Dark colours")
    srv, vc, _ = talking(w, suite)
    rows, _ = vc._records()
    mine, his = (next(r for r in rows if acts.find(s, key(x)).title in r) for x in (two, one))
    assert "by itself, by your standing setting" in mine and "You asked for it" in his and ("All the tests passed" in his or "no tests" in his)
    assert any(r.startswith("GitHub: ") and "nothing was sent" in r for r in rows) and any("Dark colours" in r and "Its folder: " in r for r in rows)


def test_no_choice_stands_out_when_hes_asked_which(w, suite, three, named) -> None:  # noqa: F811
    srv, vc, _ = talking(w, suite, understand=understood(), which={"fits": []})
    say(vc, "take something out")
    last = versioncontrol.conversation(srv.app.session)[-1]
    assert len(last["buttons"]) > 1 and last["which"] is True
