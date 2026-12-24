"""The ledger: rows, spent(), reservations, and caps shared across sessions."""

from __future__ import annotations

import datetime as dt
import sqlite3
import threading
from decimal import Decimal

import pytest
from fakes import WED_OFF

from daedalus.terminal import ledger
from daedalus.terminal.ledger import CapExceeded
from daedalus.terminal.pricing import Usage


def reserve(session="s1", when=WED_OFF, worst="0.01", session_cap=1.0, daily_cap=3.0):
    return ledger.reserve(session_id=session, model="deepseek-flash", when=when, peak=False, input_tokens=100,
                          max_tokens=8000, worst_case=Decimal(worst), session_cap=session_cap, daily_cap=daily_cap)


def test_file_location_and_wal(state_root) -> None:
    reserve()
    assert ledger.path() == state_root / "ledger.sqlite"
    con = sqlite3.connect(ledger.path())
    assert con.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    cols = [r[1] for r in con.execute("PRAGMA table_info(calls)")]
    assert cols == ["id", "ts_utc", "model", "peak", "prompt_cache_hit", "prompt_cache_miss", "completion",
                    "reasoning", "cost_usd", "estimated", "session_id", "run_id", "process", "sent"]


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
    assert sqlite3.connect(state_root / "ledger.sqlite").execute("PRAGMA user_version").fetchone()[0] == 3


def run_reserve(run_id, worst, run_cap):
    return ledger.reserve(session_id="s1", model="deepseek-flash", when=WED_OFF, peak=False, input_tokens=100,
                          max_tokens=8000, worst_case=Decimal(worst), session_cap=10.0, daily_cap=10.0,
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


def test_caps_refuse_and_write_nothing() -> None:
    reserve("s1", worst="0.90")
    with pytest.raises(CapExceeded) as exc:
        reserve("s1", worst="0.20", session_cap=1.0)
    assert exc.value.cap == "session" and "session cap" in str(exc.value)
    reserve("s2", worst="1.95", session_cap=10)
    with pytest.raises(CapExceeded) as exc:
        reserve("s3", worst="0.20", daily_cap=3.0)
    assert exc.value.cap == "daily" and "daily cap" in str(exc.value)
    assert len(ledger.rows()) == 2


def test_daily_cap_resets_at_utc_midnight() -> None:
    late = dt.datetime(2026, 11, 25, 23, 59, tzinfo=dt.timezone.utc)
    reserve("s1", late, worst="2.95", session_cap=10)
    with pytest.raises(CapExceeded):
        reserve("s2", late, worst="0.10")
    reserve("s2", late + dt.timedelta(minutes=2), worst="0.10")  # 00:01 UTC Thursday


def test_two_processes_share_the_daily_cap(gworld) -> None:
    """Reservation and cap check are one transaction, so racers can't both spend the same headroom."""
    from core_conftest import spawn
    from workers_terminal import reserve_race

    # 20 racers, each wanting $0.20 of a $3.00 day: exactly 15 may get through.
    results = spawn(reserve_race, [(str(ledger.path().parent), i) for i in range(20)])
    assert sorted(results).count("ok") == 15
    assert ledger.spent() == pytest.approx(3.0)


@pytest.mark.parametrize("cap", ["session", "daily", "goal"])
def test_parallel_calls_never_pass_the_cap(cap) -> None:
    """Break B1 target: eight agents call at once, and there's room for three calls at their worst case."""
    caps = {"session": 10.0, "daily": 10.0, "goal": 10.0} | {cap: 0.65}
    start, got = threading.Barrier(8), []

    def call(i: int) -> None:
        start.wait()
        try:
            got.append(ledger.reserve(
                session_id="s1", model="deepseek-flash", when=WED_OFF, peak=False, input_tokens=1, max_tokens=1,
                worst_case=Decimal("0.20"), session_cap=caps["session"], daily_cap=caps["daily"], run_id="t1",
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
