"""Commit 22a: whether a finished task did what was decided. The orchestrator judges, the server checks the lines it quotes, and what it
says is a fact beside Merge, never a gate."""

from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
from dataclasses import replace

import httpx2
import pytest
from core_conftest import git, git_commit_all, write_note
from fakes import reply_chunks, usage
from parallel import writes
from test_loop import plain, proj, turn  # noqa: F401  (proj is a fixture)
from test_parallel import plan, show, two  # noqa: F401  (two is a fixture)
from test_planrun import statuses
from test_several import finish, run_it, several
from web_helpers import action, client, on_versions, tab

from daedalus.app import describe, orchestrator, planpage
from daedalus.core import planruns
from daedalus.terminal import followed, ledger, planrun
from daedalus.terminal import loop as goal_loop
from daedalus.terminal import meter as pricing
from daedalus.web.server import WebUI

RAISES = "An empty list raises ValueError in src/a.py."
PRINTS = "A = 0  # prints a message"
OBEYS = "A = 2  # raises ValueError"


@pytest.fixture
def decided(two):  # noqa: F811
    """He decided something for this plan. Two older decisions are about src/a.py too, and nobody gave them to it."""
    (two.alpha / "plans/stats-v1.md").write_text(
        "---\ntype: plan\nstatus: accepted\ntasks:\n- {id: t1, files: [src/a.py]}\n---\n# Stats\n")
    write_note(two.alpha, "decisions/empty-list.md", "decision", f"# What happens when the list is empty\n\n## Decision\n\n{RAISES}\n",
               related=["[[plans/mathx-v1]]"])
    write_note(two.alpha, "decisions/old-work.md", "decision", "# Rounding\n\n## Decision\n\nRound half up.\n",
               related=["[[plans/stats-v1]]"])
    write_note(two.alpha, "decisions/names-the-file.md", "decision", "# Naming\n\n## Decision\n\nNames are short.\n",
               related=["[[storage-engine]]"], code=["src/a.py"])
    write_note(two.alpha, "decisions/elsewhere.md", "decision", "# Logs\n\n## Decision\n\nLogs are JSON.\n", related=["[[storage-engine]]"])
    write_note(two.alpha, "decisions/not-yet.md", "decision", "# Maybe\n\n## Decision\n\nMaybe.\n", status="proposed",
               related=["[[plans/stats-v1]]"])
    git_commit_all(two.alpha_repo)
    return two


def says(**by_text):
    """A judge: a verdict for each decision, by a word in it; the lines are the change's own added ones unless given."""
    def judge(said: str) -> str:
        listed, change = said.split("# The change")
        added = [ln[1:] for ln in change.splitlines() if ln.startswith("+") and not ln.startswith("+++")]
        rows = []
        for n, text in re.findall(r"^(\d+)\. (.*?)(?=^\d+\. |\Z)", listed.split("# The decisions")[1], re.M | re.S):
            got = next((v for k, v in by_text.items() if k in text), None)
            if got is not None and "src/a.py" not in change:
                got = ("can't tell", [])  # it's about src/a.py, and this task doesn't touch that
            if got is not None:
                verdict, lines = got(change) if callable(got) else got if isinstance(got, tuple) else (got, None)
                rows.append({"n": int(n), "verdict": verdict, "lines": added[:1] if lines is None else lines, "why": "it prints a message"})
        return "Here it is:\n" + json.dumps({"decisions": rows})
    return judge


def by_code(change: str):
    return "followed" if "raises ValueError" in change.split("diff --git", 1)[1] else "not followed", None


def run_plan(w, t1, judge, t2=None):
    srv, fake = several(w, {"t1": t1, "t2": t2 or turn(*writes(b="B = 0"))})
    fake.judge = judge
    srv.app.run_plan("mathx")
    return srv, fake, planruns.latest("alpha")


def facts(srv) -> list[str]:
    return on_versions(srv.app.session)["facts"]


# What applies ---------------------------------------------------------------------------------------------------------

def test_what_applies_comes_from_the_records(decided) -> None:
    plan(decided)
    view, fm = followed.plan_note(plain(decided), type("R", (), {"slug": "mathx", "version": 1}))
    got = lambda task: [a.key for a in followed.applying(plain(decided), view, None, task, fm)]  # noqa: E731
    assert "empty-list" in got("t1") and "empty-list" in got("t2"), "it was decided for this plan"
    assert not {"elsewhere", "not-yet"} & set(got("t1")), "nothing ties it to this plan, or it isn't accepted"
    assert not {"old-work", "names-the-file"} & set(got("t1")), "it only mentions a file the plan touches"


def test_the_plans_page_names_them_before_it_runs(decided) -> None:
    plan(decided)
    (row,) = [d for d in planpage.detail(plain(decided), "mathx-v1")["decisions"] if "empty" in d["text"]]
    assert RAISES.rstrip(".") in row["text"] and row["ref"] == "[[decisions/empty-list]]" and row["verdict"] == ""


def test_the_agent_is_told_what_was_decided(decided) -> None:
    plan(decided)
    _srv, fake, _run = run_plan(decided, turn(*writes(a=OBEYS)), says(ValueError="followed"))
    assert RAISES in fake.said_to("t1") and "Round half up" not in fake.said_to("t1")


def test_a_decision_that_only_mentions_a_touched_file_isnt_beside_merge(decided) -> None:
    """Break 23.0/1 target, on both guards: what's judged, and what an older run already stored about it."""
    plan(decided)
    srv, fake, run = run_plan(decided, turn(*writes(a=OBEYS)), says(ValueError="followed", half="not followed", short="followed"))
    said = "\n".join(facts(srv))
    assert "ValueError" in said and "Round half up" not in said and "Names are short" not in said, "it wasn't given to the plan"
    rid = planruns.task(run.id, "t1").run_id
    state = goal_loop.load_state(rid)
    state["followed"]["rows"].append({"key": "old-work", "text": "Round half up", "full": "", "ref": "decisions/old-work", "verdict": "not followed",
                                      "why": "", "lines": ["x"]})
    goal_loop.save(state)
    assert "Round half up" not in "\n".join(facts(srv)), "an older check's verdict on it is shown"


def test_a_test_nobody_saw_fail_is_said_beside_merge_and_in_the_plan(decided) -> None:
    """Break 23.0/6 target."""
    why = "it guards what's there"
    plan(decided, t1={"red_test": ["tests/test_a.py::test_a", {"test": "tests/test_sum.py::test_sum", "expect": "pass", "reason": why}]})
    srv, _fake, run = run_plan(decided, turn(*writes(a=OBEYS)), says(ValueError="followed"))
    assert run.status == "done", planruns.task(run.id, "t1").text
    want = describe.not_shown_failing("tests/test_sum.py::test_sum", why)
    assert "Not shown failing first" in want and want in facts(srv), "the merge says nothing about it"
    assert want in planpage.detail(srv.app.session, "mathx-v1")["tasks"][0]["plan"], "the plan says nothing about it"


def test_the_ones_that_count_come_first_and_the_rest_are_a_count() -> None:
    row = lambda v, n: {"verdict": v, "text": f"D{n}", "why": "", "lines": [], "tasks": ["t1"]}  # noqa: E731
    said = describe.decision_facts({"rows": [row("can't tell", 1), row("followed", 2), row("can't tell", 3), row("not followed", 4)],
                                    "left": [], "why": ""})
    assert [s.split(",")[0] for s in said[:2]] == ["Not followed", "Followed"] and len(said) == 3
    assert said[2] == "The orchestrator couldn't tell whether 2 other decisions were followed."


# The whole way --------------------------------------------------------------------------------------------------------------

def test_work_that_wasnt_done_as_decided_goes_back_once_and_costs_a_try(decided) -> None:
    plan(decided, t1={"max_iterations": 3})
    srv, fake, run = run_plan(decided, [*turn(*writes(a=PRINTS)), *turn(*writes(a=OBEYS))], says(ValueError=by_code))
    assert run.status == "done" and planruns.task(run.id, "t1").iterations == 2
    assert show(decided, run, "src/a.py").strip() == OBEYS
    again = [text for t, text in fake.asked if t == "t1"][-1]
    assert "doesn't do what was decided" in again and PRINTS in again and RAISES in again
    assert any(f.startswith("Followed, as the orchestrator judges it (t1)") and OBEYS in f for f in facts(srv))
    state = goal_loop.load_state(planruns.task(run.id, "t1").run_id)
    log = (decided.alpha / f"logs/{state['goal_slug']}-02.md").read_text()
    assert "Why the try before this one wasn't done" in log and "as the orchestrator judges it" in log


def test_a_decision_that_wasnt_followed_is_in_the_merge_facts_and_doesnt_block(decided) -> None:
    """Break 22a/3 target."""
    plan(decided, t1={"max_iterations": 4})
    srv, fake, run = run_plan(decided, [*turn(*writes(a=PRINTS)), *turn(*writes(a=PRINTS + "."))], says(ValueError="not followed"))
    assert run.status == "done" and planruns.task(run.id, "t1").iterations == 2, "it went back more than once"
    item = on_versions(srv.app.session)
    first = item["facts"][0]
    assert first.startswith("Not followed, as the orchestrator judges it (t1)") and "ValueError" in first and PRINTS in first
    assert item["checks"][0] == {"ok": False, "text": "1 of your 2 decisions wasn't followed, as the orchestrator judges it. 1 of your 2 decisions couldn't be checked"}
    assert item["buttons"][0]["label"] == "Add it anyway" and item["buttons"][0]["do"] == "add", "it's his to decide"
    (row,) = [d for d in planpage.detail(srv.app.session, "mathx-v1")["decisions"] if "empty" in d["text"]]
    assert row["verdict"] == "Not followed, as the orchestrator judges it."
    told = planrun.read_runs(srv.app.session)["decisions_as_the_orchestrator_judges"]
    assert [(d["verdict"], d["tasks"]) for d in told if "ValueError" in d["decision"]] == [("not followed", ["t1"])]


def test_a_quoted_line_that_isnt_in_the_change_proves_nothing(decided) -> None:
    """Break 22a/3 target: neither "followed" nor "not followed" rests on a line the server can't find."""
    for verdict in ("followed", "not followed"):
        got = followed.check("t1", [followed.Applies("k", "Decided", "Decided")], DIFF, lambda _s, _u: json.dumps(
            {"decisions": [{"n": 1, "verdict": verdict, "lines": ["raise ValueError('empty')"], "why": "it does"}]}))
        assert (got["rows"][0]["verdict"], got["rows"][0]["lines"]) == ("can't tell", []), "it was believed"
    plan(decided, t1={"max_iterations": 3})
    srv, _fake, run = run_plan(decided, turn(*writes(a=PRINTS)), says(ValueError=("followed", ["raise ValueError('empty')"])))
    assert planruns.task(run.id, "t1").iterations == 1, "a verdict with nothing behind it cost a try"
    assert any(f.startswith("The orchestrator couldn't tell whether") for f in facts(srv)) and "ValueError" not in "\n".join(facts(srv))
    (row,) = [r for r in followed.of_plan(srv.app.session, run)["rows"] if "ValueError" in r["text"]]
    assert (row["verdict"], row["why"]) == ("can't tell", describe.JUDGE_NO_LINES)


DIFF = """\
diff --git a/src/a.py b/src/a.py
index 1..2 100644
--- a/src/a.py
+++ b/src/a.py
@@ -1,2 +1,2 @@
 import os
-A = 1
+print("empty")
"""


@pytest.mark.parametrize("quoted, kept", [
    (['print("empty")'], 1), (['+print("empty")'], 1), (["-A = 1"], 1), (['  print("empty")  ', "import os"], 2),
    (["import os"], 0), (["+++ b/src/a.py"], 0), (["index 1..2 100644"], 0), (['print("empty")', "raise ValueError"], 0), ([], 0),
    ("print", 0), ([1], 0), ([""], 0)])
def test_which_quotes_count(quoted, kept) -> None:
    """Every line is really in the change's code, and at least one was changed: context alone, or git's own lines, prove nothing."""
    assert len(followed.really_there(quoted, followed.diff_lines(DIFF))) == kept


# When it can't be checked ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("judge, why", [
    (lambda _t: "I think it's fine.", describe.JUDGE_UNREADABLE),
    (lambda _t: '{"decisions": "all good"}', describe.JUDGE_UNREADABLE),
    (lambda _t: httpx2.Response(400, json={"error": {"message": "broken"}}), "broken")])
def test_a_check_that_couldnt_run_says_how_many_decisions_nobody_checked(decided, judge, why) -> None:
    plan(decided)
    srv, _fake, run = run_plan(decided, turn(*writes(a=PRINTS)), judge)
    assert run.status == "done", "finished work waits for nothing"
    first = facts(srv)[0]
    n = len(followed._before(srv.app.session, run, "t1"))
    assert n and first.startswith("Not checked against") and why in first and "ValueError" in first


def test_with_no_budget_left_it_says_so_and_calls_nobody(decided) -> None:
    plan(decided)
    srv, fake = several(decided, {"t1": turn(*writes(a=PRINTS)), "t2": turn(*writes(b="B = 0"))})
    (decided.alpha_repo / "daedalus.toml").write_text((decided.alpha_repo / "daedalus.toml").read_text() + "\n[agents]\norchestrator_budget = 0.000001\n")
    git_commit_all(decided.alpha_repo)
    srv.app.run_plan("mathx")
    assert planruns.latest("alpha").status == "done" and not fake.judged
    assert describe.ORCHESTRATOR_OUT_JUDGE in facts(srv)[0]
    with pytest.raises(followed.NotChecked, match=describe.ORCHESTRATOR_OUT_JUDGE):
        srv.app.orchestrator.judge("another", "t1", followed.SYSTEM, "the change")
    assert "another" in srv.app.orchestrator.spent, "asked alone and refused, so now it's really used up"


def cut_first(times: int, then, about: str = ""):
    """A judge whose first ``times`` replies about a change with ``about`` in it reach the limit while it's still thinking. Two tasks
    are checked in either order."""
    left = [times]

    def judge(said: str):
        if left[0] and about in said:
            left[0] -= 1
            return reply_chunks(reasoning="Let me look at every line. " * 5, use=usage(completion=8000, reasoning=8000), cut=True)
        return then(said)
    return judge


def test_a_check_that_was_cut_off_is_made_again_with_more_room(decided) -> None:
    """★ In 23's live check one reached the limit thinking, and the biggest step of the plan was never checked."""
    plan(decided)
    srv, fake, run = run_plan(decided, turn(*writes(a=OBEYS)), cut_first(1, says(ValueError="followed"), about=OBEYS))
    assert facts(srv)[0].startswith("Followed"), "a reply that was cut off was the end of the check"
    calls = list(zip(fake.judged, fake.judge_limits, strict=True))
    assert [n for said, n in calls if OBEYS in said] == [8000, 32000]
    assert [n for said, n in calls if OBEYS not in said] == [8000], "more room is only for after a cut-off"


def test_a_check_cut_off_twice_says_so(decided) -> None:
    plan(decided)
    srv, fake, run = run_plan(decided, turn(*writes(a=OBEYS)), cut_first(99, says()))
    assert run.status == "done", "finished work waits for nothing"
    first = facts(srv)[0]
    assert first.startswith("Not checked against") and describe.JUDGE_CUT_OFF in first
    assert len(fake.judged) == 2 * len(set(fake.judged)), "each check is made twice at most"


def test_the_second_check_has_its_own_time_and_lets_others_go_first(decided, monkeypatch) -> None:
    """★ Thinking up to the limit takes half of an event turn's time, so what's left of it wouldn't do for a longer answer."""
    plan(decided)
    lane, made = [], []
    real_turn, real_check, real_timed = orchestrator.Lane.turn, orchestrator.Lane.check, orchestrator._Timed
    monkeypatch.setattr(orchestrator.Lane, "turn", lambda self, **kw: lane.append("alone") or real_turn(self, **kw))
    monkeypatch.setattr(orchestrator.Lane, "check", lambda self: lane.append("beside others") or real_check(self))
    monkeypatch.setattr(orchestrator, "_Timed", lambda *a: made.append(a[2]) or real_timed(*a))
    srv, fake = several(decided, {"t1": [], "t2": []})
    fake.judge = cut_first(1, lambda _said: "It does.")
    assert srv.app.orchestrator.judge("r1", "t1", followed.SYSTEM, "the change") == "It does."
    assert lane == ["beside others", "alone"], "the orchestrator was held through both"
    assert len(made) == 2 and made[1] > made[0], "the second had only what the first left"


def test_parts_that_finish_together_are_checked_together(decided, monkeypatch) -> None:
    """★ In his first rehearsal three parts were done within a second, and the fourth waited a minute while they were checked one by one."""
    plan(decided)
    both, streams = threading.Barrier(2), []
    real = WebUI.stream
    monkeypatch.setattr(WebUI, "stream", lambda self, task="": streams.append(task) or real(self, task))

    def judge(said: str) -> str:
        both.wait(20)  # ★ broken, and the check with it, if the other isn't under way too
        return says(ValueError="followed")(said)

    srv, fake, run = run_plan(decided, turn(*writes(a=OBEYS)), judge)
    assert run.status == "done" and len(fake.judged) == 2 and facts(srv)[0].startswith("Followed")
    assert {"orchestrator t1", "orchestrator t2"} <= set(streams), "the page's meter would count only one of the two"


def test_what_another_check_holds_back_isnt_spent(decided) -> None:
    """★ Each call reserves the most it could cost. Two at once, and the second is refused with nearly all of the budget still there: taken
    at its word, the orchestrator would be out of budget for the rest of the plan."""
    plan(decided)
    srv, fake = several(decided, {"t1": [], "t2": []})
    orch, cfg = srv.app.orchestrator, srv.app.cfg
    most = float(pricing.worst_case(200, cfg.max_tokens, cfg.model, ledger.utc_now()))
    (decided.alpha_repo / "daedalus.toml").write_text((decided.alpha_repo / "daedalus.toml").read_text() + f"\n[agents]\norchestrator_budget = {most * 1.6:.6f}\n")

    def judge(said: str) -> str:
        until = time.monotonic() + 20
        while said == "first" and not orch.lane.queued and time.monotonic() < until:
            time.sleep(0.01)  # until the second was refused and waits to be asked alone
        return f"about the {said}"

    fake.judge, got = judge, {}
    threads = [threading.Thread(target=lambda n=n: got.update({n: orch.judge("r1", n, followed.SYSTEM, n)})) for n in ("first", "second")]
    threads[0].start()
    until = time.monotonic() + 20
    while not fake.judged and time.monotonic() < until:
        time.sleep(0.01)
    threads[1].start()
    for t in threads:
        t.join(30)
    assert got == {"first": "about the first", "second": "about the second"} and not orch.spent


def test_a_change_too_long_to_read_isnt_cut_and_isnt_judged() -> None:
    asked = []
    got = followed.check("t1", [followed.Applies("k", "Decided", "Decided")], DIFF + "+x\n" * followed.MAX_DIFF, lambda *a: asked.append(a))
    assert not asked and got["rows"] == [] and got["problem"] == describe.JUDGE_TOO_LONG and len(got["left"]) == 1


def test_the_judges_tokens_are_the_orchestrators_and_not_the_tasks(decided) -> None:
    plan(decided)
    _srv, _fake, run = run_plan(decided, turn(*writes(a=OBEYS)), says(ValueError="followed"))
    t1 = planruns.task(run.id, "t1").run_id
    with sqlite3.connect(ledger.path()) as con:
        rows = con.execute("SELECT agent, run_id FROM calls").fetchall()
    assert {a for a, r in rows if r == f"orchestrator-{run.id}"} == {"orchestrator"} and {a for a, r in rows if r == t1} == {"backend"}


# What comes after "not followed" ----------------------------------------------------------------------------------------------

def test_a_finished_try_stands_when_the_next_ones_come_to_nothing(decided) -> None:
    """★ The judgement never costs him finished work: the try it sent back is still what he can merge."""
    plan(decided, t1={"max_iterations": 2})
    srv, _fake, run = run_plan(decided, [*turn(*writes(a=PRINTS)), *turn(*writes(a="A = 1"))], says(ValueError="not followed"))
    assert statuses(run.id)[0] == ("t1", "done", None) and run.status == "done"
    assert show(decided, run, "src/a.py").strip() == PRINTS, "the broken try is what he'd merge"
    assert facts(srv)[0].startswith("Not followed") and planruns.task(run.id, "t1").iterations == 2
    assert "back to iter" in git(decided.alpha_repo, "log", "--format=%s", run.branch), "nothing was thrown away"


def test_stop_during_the_check_goes_on_with_only_that(decided) -> None:
    plan(decided)
    srv, fake = several(decided, {"t1": turn(*writes(a=OBEYS)), "t2": turn(*writes(b="B = 0"))})
    asked, go = threading.Event(), threading.Event()

    def slow(said: str) -> str:
        if OBEYS in said and not go.is_set():
            asked.set()
            assert go.wait(20)
        return says(ValueError="followed")(said)

    fake.judge = slow
    with client(srv) as c, tab(c) as (ws, _):
        run_it(ws)
        assert asked.wait(20)
        ws.send_json({"v": 1, "type": "cancel"})
        assert srv.ui.cancelled.wait(20)
        go.set()
        finish(ws)
        run = planruns.latest("alpha")
        assert (planruns.task(run.id, "t1").status, planruns.task(run.id, "t1").stop_reason) == ("stopped", "interrupted")
        assert action(ws, "resume", {"plan": "mathx"}, aid="r2")["ok"]
    t1 = planruns.task(run.id, "t1")
    assert (t1.status, t1.iterations) == ("done", 1), "stopping it cost a try"
    assert any(f.startswith("Followed") for f in facts(srv))


# Before the work is finished (commit 22g) ------------------------------------------------------------------------------------

def judged_as(monkeypatch, run, red=(), **verdicts):
    """The finished run ``run``, with each task's verdict on the empty list; one that has none isn't done. ``red``: they only write tests."""
    tasks = planruns.tasks(run.id)
    real_note, real_applying = followed.plan_note, followed.applying
    monkeypatch.setattr(planruns, "tasks", lambda _id: [replace(t, status="done" if t.task_id in verdicts else "stopped") for t in tasks])
    states = {t.run_id: {**goal_loop.load_state(t.run_id), "followed": verdicts.get(t.task_id)} for t in tasks}
    monkeypatch.setattr(goal_loop, "load_state", lambda rid: states[rid])

    def note(session, r):
        view, fm = real_note(session, r)
        return replace(view, tasks=tuple(replace(t, goal="red" if t.id in red else "green") for t in view.tasks)), fm

    monkeypatch.setattr(followed, "plan_note", note)
    monkeypatch.setattr(followed, "applying", lambda s, v, r=None, task=None, fm=None, accepted=None: [
        a for a in real_applying(s, v, r, None, fm, accepted) if a.key == "empty-list"])


def verdict(v: str) -> dict:
    return {"rows": [{"key": "empty-list", "text": RAISES, "ref": "decisions/empty-list", "verdict": v, "why": "", "lines": ["x"]}], "left": [], "problem": ""}


def not_checked() -> dict:
    return {"rows": [], "left": [{"key": "empty-list", "text": RAISES}], "problem": "it took too long"}


@pytest.fixture
def ran(decided):
    plan(decided)
    srv, _fake, run = run_plan(decided, turn(*writes(a=OBEYS)), says(ValueError="followed"))
    assert run.status == "done"
    return srv, run


def test_nothing_is_followed_while_a_task_it_applies_to_isnt_done(ran, monkeypatch) -> None:
    """Break 22g/3 target. The live check's case: only the failing tests were there, and the page said "Followed"."""
    srv, run = ran
    judged_as(monkeypatch, run, red={"t1"}, t1=verdict("followed"))
    said = followed.of_plan(srv.app.session, run)
    assert said["rows"] == [], "followed, and the code isn't written"
    assert (len(said["left"]), said["why"]) == (1, "t2 isn't done")
    (row,) = [d for d in planpage.detail(srv.app.session, "mathx-v1")["decisions"] if "empty" in d["text"]]
    assert row["verdict"] == describe.VERDICT_LATER


def test_one_that_wasnt_followed_is_said_at_once(ran, monkeypatch) -> None:
    srv, run = ran
    judged_as(monkeypatch, run, t1=verdict("not followed"))
    assert [r["verdict"] for r in followed.of_plan(srv.app.session, run)["rows"]] == ["not followed"]


@pytest.mark.parametrize("tests, code, rows, left", [
    ("followed", "can't tell", ["can't tell"], 0), ("followed", None, [], 1), ("followed", "followed", ["followed"], 0),
    ("can't tell", "followed", ["followed"], 0), ("not followed", "followed", ["not followed"], 0)])
def test_what_the_tests_show_never_hides_what_the_code_doesnt(ran, monkeypatch, tests, code, rows, left) -> None:
    """Break 22g/4 target: this is what stands beside Merge."""
    srv, run = ran
    judged_as(monkeypatch, run, red={"t1"}, t1=verdict(tests), t2=verdict(code) if code else not_checked())
    said = followed.of_plan(srv.app.session, run)
    assert ([r["verdict"] for r in said["rows"]], len(said["left"])) == (rows, left), "the tests' verdict stands for the code's"


def test_a_plan_that_only_writes_tests_keeps_its_verdict(ran, monkeypatch) -> None:
    srv, run = ran
    judged_as(monkeypatch, run, red={"t1", "t2"}, t1=verdict("followed"), t2=not_checked())
    assert [r["verdict"] for r in followed.of_plan(srv.app.session, run)["rows"]] == ["followed"]
