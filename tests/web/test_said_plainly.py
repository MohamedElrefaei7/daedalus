"""Commit 25e: sentences that were garbled, untrue or only meant for a model."""

from __future__ import annotations

import inspect
from types import SimpleNamespace

import pytest
from core_conftest import head
from test_loop import plain
from vc_help import talking
from versions_help import finished, key, proj, suite, w  # noqa: F401  (three are fixtures)

from daedalus.app import acts as cards
from daedalus.app import describe, orchestrator, versioning
from daedalus.core import plain as words
from daedalus.core import versions
from daedalus.terminal import loop


# What his window says of an event -----------------------------------------------------------------------------------------------------

def test_every_event_says_what_he_sees_of_it() -> None:
    """★ Break 23 target. "Mohamed merged the plan into main (30835ba). Write your summary of it again" was in his window: technical, not true, and
    an instruction to the model. So the plain sentence can't be left out."""
    short = inspect.signature(orchestrator.Orchestrator.wake).parameters["short"]
    assert short.default is inspect.Parameter.empty and short.kind is inspect.Parameter.KEYWORD_ONLY
    said = [describe.HEARD_UPDATED, describe.HEARD_PLAN_DONE, describe.HEARD_WAITS, describe.PLAN_STARTED, describe.PLAN_RESUMED, describe.heard_plan("failed"),
            *(describe.heard_added(x) for x in (True, False)), *(describe.heard_task("backend", x) for x in ("done", "failed", "stopped"))]
    for s in said:
        line = describe.turn_line([s], [], "")
        assert not words.not_for_a_page(line) and "Write your" not in line, line


@pytest.mark.parametrize(("who", "his", "models"), [(versions.ASKED, "You added", "Mohamed merged"), (versions.STANDING, "by your standing setting", "not by a click of his")])
def test_who_put_it_in_is_what_the_record_says(w, suite, who, his, models) -> None:  # noqa: F811
    """★ Break 24 target."""
    run = finished(w, "fares", {"src/fares.py": "F = 1\n"})
    srv, _vc, _ = talking(w, suite)
    heard = []
    srv.app.orchestrator = SimpleNamespace(wake=lambda text, plan_run, **k: heard.append((text, k["short"])))
    from daedalus.terminal import versions as acts
    srv.app.version_landed([acts.add(plain(w), key(run), runner=suite, who=who)])
    (text, short), = heard
    assert models in text and his in short and head(w.alpha_repo)[:7] not in short


# An agent's window -----------------------------------------------------------------------------------------------------------------------

def test_a_check_that_has_to_fail_isnt_bad_news() -> None:
    """★ Break 25 target: finished work said "Something isn't right yet"."""
    failed = SimpleNamespace(exit_code=1, timed_out=False, stdout_tail="1 failed", stderr_tail="")
    seen = []
    keep, loop.activity.result = loop.activity.result, lambda _c, _s, _t, body, _ok: seen.append(body)
    try:
        for before in (False, True):
            loop._with_its_result(lambda *_a: failed, before=before)(None, ["pytest", "-q"], ".")
    finally:
        loop.activity.result = keep
    e = {"kind": "run", "target_kind": "command", "target": "pytest -q", "label": "x"}
    told = [describe.plain_did(e, "ok", body.partition("\n")[0], 1) for body in seen]
    assert told[0].endswith("Something isn't right yet") and told[1] == "Tried the new checks on the code from before"


# Words made from a record ------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize(("text", "made"), [
    ("The operand is parsed by the existing `parse_number` and shown", "The operand is parsed by the existing code and shown"),
    ("Task t2 (history v1) says the list is kept", "Another part says the list is kept"),
    ("Add a new parse_number here", "Add new code here"),
])
def test_a_name_from_the_code_leaves_a_sentence_behind(text, made) -> None:
    """Break 26 target."""
    assert words.made(text, "line") == made


def test_a_short_time_is_said_once() -> None:
    assert describe.plan_costs(0.4, 3, 1.0).startswith("Less than a minute, going by 3 finished plans")
    assert describe.plan_costs(4, 3, 1.0).startswith("About 4 minutes, ")


def test_the_orchestrators_answer_has_no_ids_and_no_folders(w) -> None:  # noqa: F811
    """Break 27 target."""
    srv, _vc, _ = talking(w)
    wrong, right_ = srv.app._wording("What happened today?")
    said = "It's in src/web/page.py (item 01jz9h3e5t6y7r8w9q0a1b2c3d), see https://example.com/a/b.html."
    assert len(wrong(said)) == 2 and right_(said) == "It's in page.py, see https://example.com/a/b.html."
    assert wrong("The page shows late buses, 24/7.") == []


def test_the_card_that_throws_work_away_says_what_goes_and_what_else_there_is(w, suite) -> None:  # noqa: F811
    run = finished(w, "fares", {"src/fares.py": "F = 1\n"}, status="failed")
    srv, _vc, _ = talking(w, suite)
    a = {"slug": run.wt_slug}
    said = [cards._d_drop(a, srv.app), *cards._f_drop(a, srv.app)]
    assert "set it aside on the Versions page" in said[0] and not [x for x in said if "/" in x or "agent" in x], said


def test_all_the_ways_a_question_is_put_have_an_answer() -> None:
    """Whatever ``versioning`` can ask, there are words for yes and for no."""
    assert {*versioning.MANY, versions.DROP, versions.SEND, versions.BACK, versions.TIDY, versioning.SAFE, versioning.SAFE_ADD, versioning.PAGES} <= set(describe.VC_YES_NO)
