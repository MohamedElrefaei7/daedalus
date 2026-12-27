"""The ledger: rows, spent(), reservations, and caps shared across sessions."""

from __future__ import annotations

import datetime as dt
import sqlite3
import threading
import time
from decimal import Decimal

import pytest
from fakes import WED_OFF

from daedalus.core import activity
from daedalus.terminal import ledger
from daedalus.terminal.ledger import CapExceeded
from daedalus.terminal.pricing import Usage

pytestmark = pytest.mark.new_state  # how the file itself is made is part of what they test


def reserve(session="s1", when=WED_OFF, worst="0.01", daily_cap=3.0):
    return ledger.reserve(session_id=session, model="deepseek-flash", when=when, peak=False, input_tokens=100,
                          max_tokens=8000, worst_case=Decimal(worst), daily_cap=daily_cap)


def test_file_location_and_wal(state_root) -> None:
    reserve()
    assert ledger.path() == state_root / "ledger.sqlite"
    con = sqlite3.connect(ledger.path())
    assert con.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    cols = [r[1] for r in con.execute("PRAGMA table_info(calls)")]
    assert cols == ["id", "ts_utc", "model", "peak", "prompt_cache_hit", "prompt_cache_miss", "completion",
                    "reasoning", "cost_usd", "estimated", "session_id", "run_id", "process", "sent", "agent"]


V1_DDL = """CREATE TABLE calls (id INTEGER PRIMARY KEY AUTOINCREMENT, ts_utc TEXT NOT NULL, model TEXT NOT NULL,
peak INTEGER NOT NULL, prompt_cache_hit INTEGER NOT NULL, prompt_cache_miss INTEGER NOT NULL,
completion INTEGER NOT NULL, reasoning INTEGER NOT NULL, cost_usd REAL NOT NULL, estimated INTEGER NOT NULL,
session_id TEXT NOT NULL)"""


def test_a_v1_ledger_gains_run_id_and_keeps_its_rows(state_root) -> None:
    con = sqlite3.connect(state_root / "ledger.sqlite")
    con.execute(V1_DDL)
    con.execute("INSERT INTO calls (ts_utc, model, peak, prompt_cache_hit, prompt_cache_miss, completion, reasoning, "
                "cost_usd, estimated, session_id) VALUES ('2026-11-25T12:00:00.000000+00:00', 'deepseek-flash', 0, "
                "0, 10, 5, 0, 0.25, 0, 'old')")
    con.execute("PRAGMA user_version = 1")
    con.commit()
    con.close()
    assert ledger.spent(session_id="old") == 0.25
    (row,) = ledger.rows("old")
    assert row["run_id"] is None and (row["process"], row["sent"]) == (None, 1)
    assert ledger.reconcile() == 0, "a row from before v3 was billed, and stays"
    assert sqlite3.connect(state_root / "ledger.sqlite").execute("PRAGMA user_version").fetchone()[0] == 4


def run_reserve(run_id, worst, run_cap):
    return ledger.reserve(session_id="s1", model="deepseek-flash", when=WED_OFF, peak=False, input_tokens=100,
                          max_tokens=8000, worst_case=Decimal(worst), daily_cap=10.0,
                          run_id=run_id, run_cap=run_cap)


def test_the_goal_budget_is_checked_before_the_call_and_rows_carry_the_run(state_root) -> None:
    a = run_reserve("goal-1", "0.04", 0.10)
    run_reserve("goal-1", "0.04", 0.10)
    assert ledger.row(a)["run_id"] == "goal-1" and ledger.spent(run_id="goal-1") == pytest.approx(0.08)
    with pytest.raises(CapExceeded) as exc:
        run_reserve("goal-1", "0.04", 0.10)  # 0.08 + 0.04 > 0.10
    assert exc.value.cap == "goal" and "budget_usd is $0.10" in str(exc.value)
    assert len(ledger.rows("s1")) == 2, "a refused reservation writes nothing"
    run_reserve("goal-2", "0.04", 0.10)  # another run has its own budget


def test_reserve_settle_cancel() -> None:
    a = reserve(worst="0.05")
    r = ledger.row(a)
    assert (r["estimated"], r["cost_usd"], r["completion"]) == (1, 0.05, 8000)
    ledger.settle(a, Usage(10, 90, 50, 20), Decimal("0.001"), estimated=False)
    r = ledger.row(a)
    assert (r["prompt_cache_hit"], r["prompt_cache_miss"], r["completion"], r["reasoning"], r["estimated"]) == \
        (10, 90, 50, 20, 0)
    b = reserve()
    ledger.cancel(b)
    assert ledger.row(b) is None
    assert ledger.spent() == pytest.approx(0.001)


def test_spent_filters_by_session_and_time() -> None:
    yesterday = WED_OFF - dt.timedelta(days=1)
    ledger.settle(reserve("s1", yesterday), Usage(), Decimal("0.10"), False)
    ledger.settle(reserve("s1"), Usage(), Decimal("0.20"), False)
    ledger.settle(reserve("s2"), Usage(), Decimal("0.40"), True)
    assert ledger.spent() == pytest.approx(0.70)
    assert ledger.spent(session_id="s1") == pytest.approx(0.30)
    assert ledger.spent(since_utc=ledger.start_of_day(WED_OFF)) == pytest.approx(0.60)
    assert ledger.spent(since_utc=ledger.start_of_day(WED_OFF), session_id="s2") == pytest.approx(0.40)
    assert ledger.totals(session_id="s2").estimated_calls == 1


def test_the_cap_refuses_and_writes_nothing() -> None:
    reserve("s1", worst="2.85")
    with pytest.raises(CapExceeded) as exc:
        reserve("s2", worst="0.20")
    assert exc.value.cap == "daily" and "daily cap" in str(exc.value) and "midnight" in str(exc.value)
    assert len(ledger.rows()) == 1


def test_there_is_no_session_cap() -> None:
    """Break 1 target. One session may spend the whole day's money: nothing counts it by itself."""
    for n in range(14):
        try:
            reserve("s1", worst="0.20")
        except CapExceeded:
            pytest.fail(f"one session's spend stopped its call {n + 1}, with room left today")
    assert ledger.spent(session_id="s1") == pytest.approx(2.8)


@pytest.fixture()
def zone(monkeypatch):
    def to(name: str) -> None:
        monkeypatch.setenv("TZ", name)

    yield to
    monkeypatch.undo()
    time.tzset()


def at(text: str) -> dt.datetime:
    return dt.datetime.fromisoformat(text).astimezone(dt.timezone.utc)


def test_the_day_starts_at_his_midnight(zone) -> None:
    """Break 2 target. 7 pm in New York is midnight UTC, and it's still the same day for him."""
    zone("America/New_York")
    late, after = at("2026-11-25T23:30:00-05:00"), at("2026-11-26T00:30:00-05:00")
    assert ledger.start_of_day(late) == at("2026-11-25T00:00:00-05:00")
    reserve("s1", at("2026-11-25T18:30:00-05:00"), worst="2.95")
    with pytest.raises(CapExceeded):
        reserve("s1", late, worst="0.10")
    reserve("s1", after, worst="0.10")
    assert ledger.start_of_day(after) == at("2026-11-26T00:00:00-05:00")


@pytest.mark.parametrize("day, start, hours", [
    ("2026-03-08", "-05:00", 23),  # the clocks go forward
    ("2026-11-01", "-04:00", 25),  # and back
    ("2026-11-25", "-05:00", 24),
])
def test_a_day_of_23_or_25_hours_is_one_day(zone, day, start, hours) -> None:
    zone("America/New_York")
    midnight = at(f"{day}T00:00:00{start}")
    end = midnight + dt.timedelta(hours=hours)
    for h in (0.5, 6, hours - 0.5):  # 12:30 am, after the change, 11:30 pm
        when = midnight + dt.timedelta(hours=h)
        assert ledger.start_of_day(when) == midnight, f"{h} hours in"
    assert ledger.start_of_day(end) == end


def test_a_change_of_time_zone_counts_at_once(zone) -> None:
    when = at("2026-11-25T23:30:00-05:00")
    zone("America/New_York")
    assert ledger.start_of_day(when) == at("2026-11-25T00:00:00-05:00")
    zone("Asia/Tokyo")  # he landed; daedalus kept running
    assert ledger.start_of_day(when) == at("2026-11-26T00:00:00+09:00")


def test_a_day_by_agent_adds_up_to_the_ledger(state_root) -> None:
    """Break 3's other half. Whoever made each call, and calls from before the ledger said who."""
    for agent, usage in (("backend", Usage(10, 90, 50, 0)), ("tests", Usage(0, 7, 3, 1)), ("backend", Usage(1, 2, 3, 0))):
        with activity.acting(agent):
            ledger.settle(reserve(), usage, Decimal("0.01"), estimated=False)
    ledger.settle(reserve(), Usage(5, 5, 5, 0), Decimal("0.01"), estimated=False)
    with sqlite3.connect(ledger.path()) as con:
        con.execute("UPDATE calls SET agent = NULL WHERE agent = 'unknown'")
    day, t = ledger.day(WED_OFF), ledger.totals(since_utc=ledger.start_of_day(WED_OFF))
    assert day.agents == {None: (10, 5), "backend": (103, 53), "tests": (7, 3)}
    assert (day.input, day.output) == (t.prompt_cache_hit + t.prompt_cache_miss, t.completion)
    assert day.cost_usd == pytest.approx(t.cost_usd)


def test_an_agent_keeps_its_colour() -> None:
    """Break 5 target."""
    first = ledger.colours(["orchestrator", "backend", "tests"])
    assert first == {"orchestrator": 1, "backend": 2, "tests": 3}
    more = ledger.colours(["orchestrator", "auth", "backend", "tests"])  # a new note, first by name
    assert {a: more[a] for a in first} == first and more["auth"] == 4


def test_two_processes_share_the_daily_cap(gworld) -> None:
    """Reservation and cap check are one transaction, so racers can't both spend the same headroom."""
    from core_conftest import spawn
    from workers_terminal import reserve_race

    # 20 racers, each wanting $0.20 of a $3.00 day: exactly 15 may get through.
    results = spawn(reserve_race, [(str(ledger.path().parent), i) for i in range(20)])
    assert sorted(results).count("ok") == 15
    assert ledger.spent() == pytest.approx(3.0)


@pytest.mark.parametrize("cap", ["daily", "goal"])
def test_parallel_calls_never_pass_the_cap(cap) -> None:
    """Break B1 target: eight agents call at once, and there's room for three calls at their worst case."""
    caps = {"daily": 10.0, "goal": 10.0} | {cap: 0.65}
    start, got = threading.Barrier(8), []

    def call(i: int) -> None:
        start.wait()
        try:
            got.append(ledger.reserve(
                session_id="s1", model="deepseek-flash", when=WED_OFF, peak=False, input_tokens=1, max_tokens=1,
                worst_case=Decimal("0.20"), daily_cap=caps["daily"], run_id="t1",
                run_cap=caps["goal"]))
        except CapExceeded as e:
            assert e.cap == cap

    threads = [threading.Thread(target=call, args=(i,)) for i in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert ledger.spent() <= 0.65, f"{len(got)} calls got through, for ${ledger.spent():.2f} of $0.65"
    assert len(got) == 3


def test_a_crash_before_the_request_leaves_gives_its_reservation_back(state_root) -> None:
    """Break B4 target. After the request leaves, the call may be billed, so its worst case stays."""
    from core_conftest import spawn
    from workers_terminal import reserve_and_die

    spawn(reserve_and_die, [(str(state_root), False)])
    spawn(reserve_and_die, [(str(state_root), True)])
    mine = reserve(worst="0.01")  # this process is alive: its call is about to leave
    assert ledger.spent() == pytest.approx(0.81)
    assert ledger.reconcile() == 1, "the reservation of a request that never left is still held"
    assert ledger.spent() == pytest.approx(0.41) and ledger.row(mine) is not None
