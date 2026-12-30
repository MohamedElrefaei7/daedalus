"""Commit 26.0: the daily cap, now that work goes on without him. A fake provider and a fake clock: nothing here costs anything."""

from __future__ import annotations

import datetime as dt
import re
import threading
import time
from decimal import Decimal

import pytest
from core_conftest import git, write_raw
from parallel import ByTask, Several, Truth, writes
from test_loop import plain, project, turn
from test_plain_text import a_run, trips
from test_planrun import make_plan, runner_for, statuses, task, with_spec
from test_parallel import two  # noqa: F401  (a fixture)
from vc_help import say, talking
from versions_help import proj, suite, w  # noqa: F401  (fixtures)

from daedalus.app import about, describe, strip, waiting
from daedalus.core import items, planning, planruns
from daedalus.terminal import ledger
from daedalus.terminal.config import load_config

SIX = ("backend", "tests", "maps", "fares", "looks", "words")
NEW_YORK = "America/New_York"


class Clock:
    """The time everything here is told. He lives in New York."""

    def __init__(self, monkeypatch, at: str, zone: str = NEW_YORK) -> None:
        monkeypatch.setenv("TZ", zone)
        time.tzset()
        self.set(at)
        monkeypatch.setattr(ledger, "utc_now", lambda: self.at)

    def set(self, at: str) -> None:
        self.at = dt.datetime.fromisoformat(at).astimezone(dt.UTC)


@pytest.fixture
def clock(monkeypatch):
    yield lambda at, zone=NEW_YORK: Clock(monkeypatch, at, zone)
    monkeypatch.undo()
    time.tzset()


@pytest.fixture
def cap(tmp_path):
    """His own file: what it says counts at once."""
    path = tmp_path / "config.toml"

    def to(dollars: float):
        path.write_text(f"daily_cap = {dollars}\n")
        return load_config(path)
    return to


@pytest.fixture
def team(tmp_path, monkeypatch, _golden_git_world):
    """Six agents, each with a file and a failing test of its own."""
    def more(w) -> None:  # noqa: F811
        for rel in ("tests/test_x.py", "tests/test_y.py"):
            (w.alpha_repo / rel).unlink()
        like = (w.alpha / "agents/tests.md").read_text()
        for n, slug in enumerate(SIX):
            write_raw(w.alpha_repo, f"src/f{n}.py", "A = 1\n")
            write_raw(w.alpha_repo, f"tests/test_f{n}.py", f'def test_f{n}():\n    assert src("f{n}").A != 1\n')
            if slug not in ("backend", "tests"):
                text = re.sub(r"^name: .*$", f"name: {slug.capitalize()}", like, flags=re.M)
                (w.alpha / f"agents/{slug}.md").write_text(text)
            note = w.alpha / f"agents/{slug}.md"
            note.write_text(re.sub(r"^owns: .*$", f'owns: ["src/f{n}.py", "tests/test_f{n}.py"]', note.read_text(), flags=re.M))
        toml = w.alpha_repo / "daedalus.toml"
        toml.write_text(toml.read_text() + "\n[agents]\nmax_agents = 6\n")
        git(w.alpha_repo, "add", "-A")
        git(w.alpha_repo, "commit", "-q", "-m", "six")
        with_spec(w)
    return project(tmp_path, monkeypatch, "team", more)


def six_tasks(w) -> None:  # noqa: F811
    make_plan(w, *(task(f"t{n + 1}", agent=slug, after=[], files=[f"src/f{n}.py"], red_test=[f"tests/test_f{n}.py::test_f{n}"],
                        done_when=f"pytest -q tests/test_f{n}.py", budget_usd=0.1) for n, slug in enumerate(SIX)))


def spend(dollars: float, at: str | None = None, run_id: str | None = None) -> None:
    when = dt.datetime.fromisoformat(at).astimezone(dt.UTC) if at else ledger.utc_now()
    row = ledger.reserve(session_id="s", model="deepseek-flash", when=when, peak=False, input_tokens=1, max_tokens=1, worst_case=Decimal(str(dollars)),
                         daily_cap=1000.0, run_id=run_id)
    ledger.sending(row)


# Six at work --------------------------------------------------------------------------------------------------------------------------------

def test_six_agents_at_the_cap_finish_what_was_reserved_and_start_nothing(team, cap, clock) -> None:
    """★ All six are in a call when the day's money is used up. Each of those calls ends as it would have, inside what was put aside for it,
    and not one more is sent. After midnight nothing starts by itself, and his press goes on with all six."""
    now = clock("2026-11-25T22:00:00-05:00")
    cfg, together, reserved = cap(1.0), threading.Barrier(6), []

    def first(n: int, reply):
        def go():
            if together.wait(20) == 0:  # all six are out: this is when somebody else's work uses up the day
                reserved.append(ledger.spent())
                cap(0.0001)
            together.wait(20)
            return reply
        return go
    scripts = {}
    for n in range(6):
        call, last = turn(*writes(**{f"f{n}": "A = 0"}))
        scripts[f"t{n + 1}"] = [first(n, call), last]
    six_tasks(team)
    fake = ByTask(scripts)
    run = runner_for(team, fake, Several(), Truth(), cfg=cfg).run("mathx")
    assert len(fake.asked) == 6, f"{len(fake.asked) - 6} calls were sent after the cap was reached"
    assert statuses(run.id) == [(f"t{n}", "stopped", "daily_cap") for n in range(1, 7)] and run.stop_reason == "daily_cap"
    assert 0 < ledger.spent() <= reserved[0], "they cost more than what was put aside for them"
    cap(1.0)
    spend(1.0 - ledger.spent(since_utc=ledger.start_of_day(ledger.utc_now())))  # the day is full, and stays full

    (item,) = waiting.listed(plain(team), cfg=cfg)
    assert item["heading"] == describe.CAP_HEADING and item["buttons"] == []
    assert item["why"] == "Paused: mathx plan. Nothing is lost. $1.00 of today's $1 is spent. From midnight there's money again, and it goes on when you press Resume here."
    d = strip.read(plain(team), [item])
    assert len(d["blocks"]) == 1 and d["count"] == 1, "he's told about it more than once"

    now.set("2026-11-26T00:00:30-05:00")
    (item,) = waiting.listed(plain(team), cfg=cfg)
    assert item["heading"] == describe.CAP_FREE and [b["name"] for b in item["buttons"]] == ["resume"]
    assert len(fake.asked) == 6 and planruns.get(run.id).status == "stopped", "it started by itself"
    again = runner_for(team, fake, Several(), Truth(), cfg=cfg).run("mathx")
    assert (again.id, again.status) == (run.id, "done"), statuses(run.id)
    assert waiting.listed(plain(team), cfg=cfg) == []


# One cap for everything -------------------------------------------------------------------------------------------------------------------

def test_one_cap_for_every_project_the_orchestrator_and_version_control(w, suite, cap, clock) -> None:  # noqa: F811
    """What another project, the orchestrator and version control spent counts for all of them, and it stops them all."""
    clock("2026-11-25T12:00:00-05:00")
    srv, vc, fake = talking(w, suite, understand={"wants": "question"}, answer="Nothing was added today.")
    srv.app.cfg = cfg = cap(1.0)
    for who, run_id in (("backend", "another project's work"), ("orchestrator", "orchestrator-x"), ("version-control", "version-control-beta-2026-11-25")):
        spend(0.33, run_id=run_id)
    assert ledger.spent() == pytest.approx(0.99)
    assert "added today" in say(vc, "what was added today")[-1].text, "there's a cent left"
    spend(0.02)
    asked = len(fake.told)
    assert say(vc, "what was added today")[-1].text == describe.VC_DAY_SPENT and len(fake.told) == asked
    with pytest.raises(ledger.CapExceeded) as e:
        ledger.reserve(session_id="s", model="deepseek-flash", when=ledger.utc_now(), peak=False, input_tokens=1, max_tokens=1, worst_case=Decimal("0.01"),
                       daily_cap=cfg.cap())
    assert e.value.cap == "daily"


@pytest.mark.parametrize(("before", "after"), [("2026-11-25T23:59:00-05:00", "2026-11-26T00:00:00-05:00"), ("2026-03-08T23:59:00-04:00", "2026-03-09T00:00:00-04:00"),
                                               ("2026-11-01T23:59:00-05:00", "2026-11-02T00:00:00-05:00")])
def test_his_midnight_gives_the_day_back_and_utcs_doesnt(w, suite, cap, clock, before, after) -> None:  # noqa: F811
    """Also on the days of 23 and 25 hours. Version control's own share goes by the same midnight."""
    now = clock(before[:11] + "00:30:00" + ("-05:00" if "03-08" in before else "-04:00" if "11-01" in before else before[19:]))
    srv, vc, fake = talking(w, suite, understand={"wants": "question"}, answer="Nothing.")
    srv.app.cfg = cap(1.0)
    spend(1.0)
    for at in (before[:11] + "19:30:00" + before[19:], before):  # the first is after midnight in UTC, on every one of these days
        now.set(at)
        assert say(vc, "what was added")[-1].text == describe.VC_DAY_SPENT, at
    assert not fake.told
    now.set(after)
    assert say(vc, "what was added")[-1].text == "Nothing."


def test_version_controls_own_share_lasts_until_his_midnight(w, suite, cap, clock, monkeypatch) -> None:  # noqa: F811
    now = clock("2026-11-25T18:30:00-05:00")
    srv, vc, _ = talking(w, suite, understand={"wants": "question"}, answer="Nothing.")
    srv.app.cfg = cap(5.0)
    runs = []
    from daedalus.app import versioncontrol

    real = versioncontrol.metered_call
    monkeypatch.setattr(versioncontrol, "metered_call", lambda *a, **k: (runs.append(k["run_id"]), real(*a, **k))[1])
    for at in ("2026-11-25T18:30:00-05:00", "2026-11-25T19:30:00-05:00", "2026-11-26T00:10:00-05:00"):
        now.set(at)
        say(vc, "what was added")
    days = [r[-10:] for r in runs]
    assert days == ["2026-11-25"] * 4 + ["2026-11-26"] * 2, "its share came back at midnight in another time zone"
    assert about.today() == dt.date(2026, 11, 26)


# After a restart -----------------------------------------------------------------------------------------------------------------------------

def test_a_restart_doesnt_give_the_money_back(state_root, clock) -> None:
    """★ Break 26.0/4 target: another process spent 99 cents and is gone."""
    from core_conftest import spawn
    from workers_terminal import spend_and_leave

    clock("2026-11-25T12:00:00-05:00")
    spawn(spend_and_leave, [(str(state_root), "2026-11-25T17:00:00+00:00", "0.99")])
    ledger.reconcile()
    assert ledger.spent(since_utc=ledger.start_of_day(ledger.utc_now())) == pytest.approx(0.99)

    def call(worst: str) -> int:
        return ledger.reserve(session_id="new", model="deepseek-flash", when=ledger.utc_now(), peak=False, input_tokens=1, max_tokens=1, worst_case=Decimal(worst), daily_cap=1.0)
    with pytest.raises(ledger.CapExceeded):
        call("0.02")
    call("0.01")
    with pytest.raises(ledger.CapExceeded):
        call("0.001")


def test_two_agents_at_the_same_moment_never_pass_a_dollar(state_root, clock) -> None:
    """★ Break 26.0/3 target: 95 cents are spent, and each of the two wants four."""
    clock("2026-11-25T12:00:00-05:00")
    spend(0.95)
    start, got = threading.Barrier(2), []

    def call() -> None:
        start.wait()
        try:
            got.append(ledger.reserve(session_id="s", model="deepseek-flash", when=ledger.utc_now(), peak=False, input_tokens=1, max_tokens=1,
                                      worst_case=Decimal("0.04"), daily_cap=1.0))
        except ledger.CapExceeded:
            pass
    threads = [threading.Thread(target=call) for _ in range(2)]
    [t.start() for t in threads], [t.join() for t in threads]
    assert ledger.spent() <= 1.0, f"${ledger.spent():.2f} of $1.00 is promised"
    assert len(got) == 1


# One message ---------------------------------------------------------------------------------------------------------------------------------

def test_a_plan_and_the_planning_that_the_cap_paused_are_one_message(two, cap, clock) -> None:  # noqa: F811
    now = clock("2026-11-25T12:00:00-05:00")
    a_run(two, trips(two), "stopped", ("t1", "done"), ("t2", "stopped"), ("t3", "stopped"), reason="daily_cap")
    p = planning.ask("alpha", "Something new.")
    planning.begin(p.id)
    cfg = cap(1.0)
    spend(1.0)
    planning.pause(p.id, "budget", str(ledger.CapExceeded("daily", 1.0, 1.0, 0.01)))
    (item,) = waiting.listed(plain(two), cfg=cfg)
    assert item["kind"] == items.CAP and "Saved trips" in item["why"] and describe.CAP_PLANNING in item["why"] and "Nothing is lost" in item["why"]
    d = strip.read(plain(two), [item])
    assert d["count"] == 1, "he's told twice"
    now.set("2026-11-26T00:01:00-05:00")
    (item,) = waiting.listed(plain(two), cfg=cfg)
    assert [(b["name"], b["args"]) for b in item["buttons"]] == [("resume", {"plan": "saved-trips-v1"}), ("planning_again", {"id": p.id})]


def test_planning_that_used_up_its_own_share_is_a_message_of_its_own(two) -> None:  # noqa: F811
    p = planning.ask("alpha", "Something new.")
    planning.begin(p.id)
    planning.pause(p.id, "budget", str(ledger.CapExceeded("goal", 0.5, 0.5, 0.01)))
    (item,) = waiting.listed(plain(two))
    assert item["kind"] == items.PLANNING


def test_nothing_it_says_about_the_cap_promises_that_it_goes_on_alone() -> None:
    said = [describe.STUCK_WHY["daily_cap"], describe.cap_why(1.0, 1.0, False, ["Saved trips"]), describe.cap_why(0.0, 1.0, True, ["Saved trips"]), describe.VC_DAY_SPENT, describe.VC_SPENT]
    assert not [t for t in said if "tomorrow" in t or "goes on at midnight" in t]
