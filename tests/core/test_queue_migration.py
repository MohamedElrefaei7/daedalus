"""Queue migrations open real old files and keep every row (commit 11 follow-up A4)."""

from __future__ import annotations

import hashlib
import re
import sqlite3
from contextlib import closing

import pytest
from queue_fixtures import (V3_STATUSES, all_table_sql, build_queue, dump, sample_changesets, sample_proposals,
                            table_sql)

from daedalus.core import planning, queue
from daedalus.terminal import ledger

pytestmark = pytest.mark.new_state  # how the file itself is made is part of what they test


@pytest.fixture
def v3(state_root, monkeypatch):
    """A v3 queue with a row in every v3 status and a multi-path change set, plus a ledger with rows.

    Reconciliation is off: the 'applying' rows here point at no real repo, and this test is about the
    migration keeping them byte for byte (reconciliation has its own tests)."""
    monkeypatch.setattr(queue, "_reconciling", True)
    build_queue(queue.queue_path(), 3)
    with ledger.connect() as con:
        for i in range(3):
            con.execute("INSERT INTO calls (ts_utc, model, peak, prompt_cache_hit, prompt_cache_miss, completion, "
                        "reasoning, cost_usd, estimated, session_id, run_id) VALUES (?, 'deepseek-flash', 0, 1, 2, 3, "
                        "4, 0.01, 0, 's1', ?)", (f"2026-11-27T0{i}:00:00+00:00", "r1" if i else None))
    return queue.queue_path()


def _ledger_digest() -> str:
    con = sqlite3.connect(ledger.path())
    try:
        rows = con.execute("SELECT * FROM calls ORDER BY id").fetchall()
        return hashlib.sha256(repr((con.execute("PRAGMA user_version").fetchone(), rows)).encode()).hexdigest()
    finally:
        con.close()


def test_the_fixture_really_is_v3(v3) -> None:
    before = dump(v3)
    assert before["user_version"] == 3 and [p["status"] for p in before["proposals"]] == list(V3_STATUSES)
    assert "superseded" not in table_sql(v3, "proposals")
    con = sqlite3.connect(v3)
    try:
        with pytest.raises(sqlite3.IntegrityError):
            con.execute("UPDATE proposals SET status = 'superseded' WHERE id = ?", (before["proposals"][0]["id"],))
    finally:
        con.close()


def test_v3_to_v4_keeps_every_row_and_column(v3) -> None:
    before = dump(v3)
    ledger_before = _ledger_digest()
    with queue.connect() as con:
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    after = dump(v3)
    assert after["user_version"] == queue.SCHEMA_VERSION >= 4
    assert len(after["proposals"]) == len(before["proposals"]) == len(V3_STATUSES)
    assert after["proposals"] == before["proposals"] == sample_proposals()  # every column of every row
    sets, paths = sample_changesets()
    assert after["changesets"] == before["changesets"] and len(after["changesets"]) == len(sets)
    assert after["changeset_paths"] == before["changeset_paths"] and len(after["changeset_paths"]) == len(paths)
    assert [p[5] for p in after["changeset_paths"]][:3] == [b"# x\n", b"answered: true\n", None]  # BLOBs intact
    assert "superseded" not in table_sql(v3, "proposals") and "proposal_statuses" in table_sql(v3, "proposals")
    assert table_sql(v3, "proposals_by_status") is not None and table_sql(v3, "proposals_new") is None
    assert _ledger_digest() == ledger_before  # the queue migration never touches the ledger
    assert queue.transition(before["proposals"][0]["id"], "pending", "superseded")  # the new status works


class _FailsMidRebuild(sqlite3.Connection):
    """Raises after the rows are copied into proposals_new, before the old table is dropped."""

    def execute(self, sql, *args):
        if sql.strip() == "DROP TABLE proposals":
            raise sqlite3.OperationalError("injected: disk I/O error")
        return super().execute(sql, *args)


def test_a_failed_rebuild_leaves_the_file_at_v3_with_every_row(v3, monkeypatch) -> None:
    before = dump(v3)
    real_connect = sqlite3.connect
    monkeypatch.setattr(queue.sqlite3, "connect", lambda *a, **k: real_connect(*a, factory=_FailsMidRebuild, **k))
    with pytest.raises(sqlite3.OperationalError, match="injected"):
        queue.connect()
    monkeypatch.setattr(queue.sqlite3, "connect", real_connect)
    assert dump(v3) == before
    assert "superseded" not in table_sql(v3, "proposals") and table_sql(v3, "proposals_new") is None
    con = real_connect(v3)
    try:
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        con.close()


# v4 → current: v4 → v5 (commit 12) only added the plan-run tables; since v8 one rebuild covers every older file. ---

@pytest.fixture
def v4(state_root, monkeypatch):
    monkeypatch.setattr(queue, "_reconciling", True)
    build_queue(queue.queue_path(), 4, proposals=sample_proposals((*V3_STATUSES, "superseded")))
    return queue.queue_path()


def test_v4_to_v5_adds_the_plan_run_tables_and_keeps_every_row(v4) -> None:
    before, proposals_sql = dump(v4), table_sql(v4, "proposals")
    assert before["user_version"] == 4 and table_sql(v4, "plan_runs") is None
    with queue.connect() as con:
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    after = dump(v4)
    assert after["user_version"] == queue.SCHEMA_VERSION >= 5
    assert {k: v for k, v in after.items() if k != "user_version"} == \
        {k: v for k, v in before.items() if k != "user_version"}
    assert table_sql(v4, "proposals") != proposals_sql and "proposal_statuses" in table_sql(v4, "proposals")
    assert table_sql(v4, "plan_runs") and table_sql(v4, "plan_tasks") and table_sql(v4, "plan_runs_by_plan")


class _FailsAddingPlanTasks(sqlite3.Connection):
    def execute(self, sql, *args):
        if sql.strip().startswith("CREATE TABLE plan_tasks"):
            raise sqlite3.OperationalError("injected: disk I/O error")
        return super().execute(sql, *args)


def test_a_failed_v5_migration_leaves_the_file_at_v4(v4, monkeypatch) -> None:
    before = dump(v4)
    real_connect = sqlite3.connect
    monkeypatch.setattr(queue.sqlite3, "connect", lambda *a, **k: real_connect(*a, factory=_FailsAddingPlanTasks, **k))
    with pytest.raises(sqlite3.OperationalError, match="injected"):
        queue.connect()
    monkeypatch.setattr(queue.sqlite3, "connect", real_connect)
    assert dump(v4) == before and table_sql(v4, "plan_runs") is None


# v5 → v6 (commit 12b): plan_runs is rebuilt for the final_suite stop reason; plan_tasks is untouched. ---------

@pytest.fixture
def v5(state_root, monkeypatch):
    monkeypatch.setattr(queue, "_reconciling", True)
    build_queue(queue.queue_path(), 5, proposals=sample_proposals((*V3_STATUSES, "superseded")))
    return queue.queue_path()


def _plan_rows(path):
    con = sqlite3.connect(path)
    try:
        return (con.execute("SELECT * FROM plan_runs ORDER BY id").fetchall(),
                con.execute("SELECT * FROM plan_tasks ORDER BY plan_run_id, idx").fetchall())
    finally:
        con.close()


def test_v5_to_v6_rebuilds_plan_runs_keeping_every_row(v5) -> None:
    before, (runs_before, tasks_before) = dump(v5), _plan_rows(v5)
    tasks_sql = table_sql(v5, "plan_tasks")
    assert len(runs_before) == 3 and len(tasks_before) == 4 and "final_suite" not in table_sql(v5, "plan_runs")
    with queue.connect() as con:
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    runs_after, tasks_after = _plan_rows(v5)
    assert dump(v5)["user_version"] == queue.SCHEMA_VERSION
    # + final_output (v6) and merged_sha (v7); plan_tasks + batches and satisfied_sha (v7)
    assert [r[:-2] for r in runs_after] == runs_before and all(r[-2:] == (None, None) for r in runs_after)
    assert [r[:-2] for r in tasks_after] == tasks_before and all(r[-2:] == (None, None) for r in tasks_after)
    assert "task_statuses" in table_sql(v5, "plan_tasks") and tasks_sql != table_sql(v5, "plan_tasks")
    assert {k: v for k, v in dump(v5).items() if k != "user_version"} == \
        {k: v for k, v in before.items() if k != "user_version"}
    assert "run_stop_reasons" in table_sql(v5, "plan_runs") and table_sql(v5, "plan_runs_by_plan")
    from daedalus.core import planruns

    planruns.set_run("pr000000000001", "failed", reason="final_suite", text="t", final_output="1 failed")
    assert planruns.get("pr000000000001").final_output == "1 failed"


class _FailsCopyingPlanRuns(sqlite3.Connection):
    def execute(self, sql, *args):
        if sql.strip() == "DROP TABLE plan_runs":
            raise sqlite3.OperationalError("injected: disk I/O error")
        return super().execute(sql, *args)


def test_a_failed_v6_migration_leaves_the_file_at_v5(v5, monkeypatch) -> None:
    before, rows = dump(v5), _plan_rows(v5)
    real_connect = sqlite3.connect
    monkeypatch.setattr(queue.sqlite3, "connect", lambda *a, **k: real_connect(*a, factory=_FailsCopyingPlanRuns, **k))
    with pytest.raises(sqlite3.OperationalError, match="injected"):
        queue.connect()
    monkeypatch.setattr(queue.sqlite3, "connect", real_connect)
    assert dump(v5) == before and _plan_rows(v5) == rows and table_sql(v5, "plan_runs_new") is None


# v6 → v7 (commit 12c): plan_runs gains merged_sha; plan_tasks gains satisfied_at_base, batches, satisfied_sha. ---

@pytest.fixture
def v6(state_root, monkeypatch):
    monkeypatch.setattr(queue, "_reconciling", True)
    build_queue(queue.queue_path(), 6, proposals=sample_proposals((*V3_STATUSES, "superseded")))
    return queue.queue_path()


def test_v6_to_v7_keeps_every_plan_row(v6) -> None:
    before, (runs_before, tasks_before) = dump(v6), _plan_rows(v6)
    assert "merged_sha" not in table_sql(v6, "plan_runs") and runs_before[0][-1] == "3 passed"  # final_output kept
    with queue.connect() as con:
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    runs_after, tasks_after = _plan_rows(v6)
    assert dump(v6)["user_version"] == queue.SCHEMA_VERSION
    assert [r[:-1] for r in runs_after] == runs_before and all(r[-1] is None for r in runs_after)
    assert [r[:-2] for r in tasks_after] == tasks_before
    assert {k: v for k, v in dump(v6).items() if k != "user_version"} == \
        {k: v for k, v in before.items() if k != "user_version"}
    from daedalus.core import planruns

    planruns.close("pr000000000001", "abc1234")
    planruns.set_task("pr000000000003", "t1", status="satisfied_at_base", satisfied_sha="f" * 40)
    assert planruns.get("pr000000000001").closed and planruns.task("pr000000000003", "t1").finished


def test_a_failed_v7_migration_leaves_the_file_at_v6(v6, monkeypatch) -> None:
    before, rows = dump(v6), _plan_rows(v6)
    real_connect = sqlite3.connect

    class _Fails(sqlite3.Connection):
        def execute(self, sql, *args):
            if sql.strip() == "DROP TABLE plan_runs":
                raise sqlite3.OperationalError("injected: disk I/O error")
            return super().execute(sql, *args)

    monkeypatch.setattr(queue.sqlite3, "connect", lambda *a, **k: real_connect(*a, factory=_Fails, **k))
    with pytest.raises(sqlite3.OperationalError, match="injected"):
        queue.connect()
    monkeypatch.setattr(queue.sqlite3, "connect", real_connect)
    assert dump(v6) == before and _plan_rows(v6) == rows and table_sql(v6, "plan_tasks_new") is None


# v7 → v8 (commit 12c follow-ups): the last rebuild. Every status CHECK becomes a foreign key to a reference table. ---

@pytest.fixture
def v7(state_root, monkeypatch):
    monkeypatch.setattr(queue, "_reconciling", True)
    build_queue(queue.queue_path(), 7, proposals=sample_proposals((*V3_STATUSES, "superseded")))
    return queue.queue_path()


def test_v7_to_v8_keeps_every_row_and_moves_every_check_into_a_reference_table(v7) -> None:
    before, plan_before = dump(v7), _plan_rows(v7)
    assert "CHECK (status IN" in table_sql(v7, "plan_tasks")
    with queue.connect() as con:
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert con.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        for table, values in queue.reference_values().items():
            assert {r[0] for r in con.execute(f"SELECT name FROM {table}")} == set(values), table
    assert dump(v7) == {**before, "user_version": queue.SCHEMA_VERSION}
    assert _plan_rows(v7) == plan_before, "every column of every plan row"
    for name, sql in all_table_sql(v7).items():
        assert "status IN" not in sql and "stop_reason IN" not in sql, f"{name} still has a status CHECK"
        assert not name.endswith("_new")
    assert table_sql(v7, "proposals_by_status") and table_sql(v7, "plan_runs_by_plan")


def test_a_failed_v8_migration_leaves_the_file_at_v7(v7, monkeypatch) -> None:
    before, rows, ddl = dump(v7), _plan_rows(v7), all_table_sql(v7)
    real_connect = sqlite3.connect

    class _Fails(sqlite3.Connection):
        def execute(self, sql, *args):
            if sql.strip() == "DROP TABLE plan_runs":  # after proposals and changesets are already rebuilt
                raise sqlite3.OperationalError("injected: disk I/O error")
            return super().execute(sql, *args)

    monkeypatch.setattr(queue.sqlite3, "connect", lambda *a, **k: real_connect(*a, factory=_Fails, **k))
    with pytest.raises(sqlite3.OperationalError, match="injected"):
        queue.connect()
    monkeypatch.setattr(queue.sqlite3, "connect", real_connect)
    assert dump(v7) == before and _plan_rows(v7) == rows
    assert all_table_sql(v7) == ddl, "no reference table, no half-built table: the file is exactly v7"


def test_an_unknown_status_is_refused_by_its_foreign_key(state_root) -> None:
    """Bite target: a status no reference table holds can't be written, on any table."""
    from daedalus.core import planruns

    p = queue.insert(vault="alpha", rel_path="inbox/a.md", kind="create", content="x", source="human", summary="s")
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        with queue.connect() as con:
            con.execute("UPDATE proposals SET status = 'bogus' WHERE id = ?", (p.id,))
    run = planruns.create(plan_change_id=p.id, project="alpha", slug="s", version=1, branch="b", worktree_path="/w",
                          wt_slug="w", task_rows=[("t1", "task")])
    for sql in ("UPDATE plan_runs SET status = 'bogus'", "UPDATE plan_runs SET stop_reason = 'bogus'",
                "UPDATE plan_tasks SET status = 'bogus'", "UPDATE plan_tasks SET stop_reason = 'final_suite'",
                "UPDATE changesets SET status = 'bogus'"):
        with queue.connect() as con:
            con.execute("INSERT OR IGNORE INTO changesets (id, repo_path, summary, status, created_at, updated_at) "
                        "VALUES ('cs1', '/r', 's', 'applied', 't', 't')")
            with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
                con.execute(sql)
    planruns.set_run(run.id, "failed", reason="final_suite")  # a real one is fine
    assert queue.get(p.id).status == "pending" and planruns.get(run.id).stop_reason == "final_suite"


def test_a_migration_adding_a_status_changes_no_tables_ddl(state_root, monkeypatch) -> None:
    """After v8, a new status is a row in a migration: no table is rebuilt, and the new status works at once."""
    from daedalus.core import planruns

    queue.connect().close()  # a current queue
    ddl = all_table_sql(queue.queue_path())
    monkeypatch.setattr(queue, "SCHEMA_VERSION", queue.SCHEMA_VERSION + 1)
    monkeypatch.setattr(queue, "TASK_STATUSES", (*queue.TASK_STATUSES, "parked"))
    with queue.connect() as con:
        assert con.execute("PRAGMA user_version").fetchone()[0] == queue.SCHEMA_VERSION
    assert all_table_sql(queue.queue_path()) == ddl, "adding a status rebuilt or altered a table"
    p = queue.insert(vault="alpha", rel_path="inbox/a.md", kind="create", content="x", source="human", summary="s")
    run = planruns.create(plan_change_id=p.id, project="alpha", slug="s", version=1, branch="b", worktree_path="/w",
                          wt_slug="w", task_rows=[("t1", "task")])
    planruns.set_task(run.id, "t1", status="parked")
    assert planruns.task(run.id, "t1").status == "parked"


# v8 → v9 (commit 13): the context tables. The first migration under the v8 rule: tables added, nothing rebuilt. ---

@pytest.fixture
def v8(state_root, monkeypatch):
    monkeypatch.setattr(queue, "_reconciling", True)
    build_queue(queue.queue_path(), 8, proposals=sample_proposals((*V3_STATUSES, "superseded")))
    return queue.queue_path()


def test_v8_to_v9_adds_the_context_tables_and_rebuilds_nothing(v8) -> None:
    before, plan_before, ddl = dump(v8), _plan_rows(v8), all_table_sql(v8)
    assert table_sql(v8, "context_reads") is None
    with queue.connect() as con:
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    after = all_table_sql(v8)
    assert {k: v for k, v in after.items() if k in ddl} == ddl, "an existing table's DDL changed"
    assert {"context_sets", "context_active", "context_windows", "context_reads", "context_kinds",
            "context_read_tools", "context_window_openers"} <= set(after)
    assert dump(v8) == {**before, "user_version": queue.SCHEMA_VERSION} and _plan_rows(v8) == plan_before


def test_a_failed_v9_migration_leaves_the_file_at_v8(v8, monkeypatch) -> None:
    before, ddl = dump(v8), all_table_sql(v8)
    real_connect = sqlite3.connect

    class _Fails(sqlite3.Connection):
        def execute(self, sql, *args):
            if sql.strip().startswith("CREATE TABLE context_reads"):
                raise sqlite3.OperationalError("injected: disk I/O error")
            return super().execute(sql, *args)

    monkeypatch.setattr(queue.sqlite3, "connect", lambda *a, **k: real_connect(*a, factory=_Fails, **k))
    with pytest.raises(sqlite3.OperationalError, match="injected"):
        queue.connect()
    monkeypatch.setattr(queue.sqlite3, "connect", real_connect)
    assert dump(v8) == before and all_table_sql(v8) == ddl


# v9 → v10 (commit 13 follow-ups): refused reads are logged. Two columns added, nothing rebuilt. --------------------

@pytest.fixture
def v9(state_root, monkeypatch):
    monkeypatch.setattr(queue, "_reconciling", True)
    build_queue(queue.queue_path(), 9, proposals=sample_proposals((*V3_STATUSES, "superseded")))
    return queue.queue_path()


def _context_rows(path):
    con = sqlite3.connect(path)
    try:
        return {t: con.execute(f"SELECT * FROM {t} ORDER BY 1").fetchall()
                for t in ("context_sets", "context_active", "context_windows", "context_reads")}
    finally:
        con.close()


def test_v9_to_v10_adds_the_refusal_columns_and_keeps_every_read(v9) -> None:
    before, plan_before, ctx_before, ddl = dump(v9), _plan_rows(v9), _context_rows(v9), all_table_sql(v9)
    with queue.connect() as con:
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    after = all_table_sql(v9)
    assert {k: v for k, v in after.items() if k in ddl and k != "context_reads"} == \
        {k: v for k, v in ddl.items() if k != "context_reads"}, "only context_reads changes, by two added columns"
    assert after["context_reads"].startswith(ddl["context_reads"].rstrip(")").rstrip())
    assert "refused INTEGER NOT NULL DEFAULT 0" in after["context_reads"] and "refusal TEXT" in after["context_reads"]
    ctx = _context_rows(v9)
    assert ctx["context_reads"] == [(*r, 0, None) for r in ctx_before["context_reads"]], "old reads are not refused"
    assert {k: v for k, v in ctx.items() if k != "context_reads"} == \
        {k: v for k, v in ctx_before.items() if k != "context_reads"}
    assert dump(v9) == {**before, "user_version": queue.SCHEMA_VERSION} and _plan_rows(v9) == plan_before


def test_a_refused_read_with_a_size_is_refused_by_the_queue_itself(v9) -> None:
    queue.connect().close()
    con = sqlite3.connect(queue.queue_path())
    try:
        for chars, refused, refusal in ((12, 1, "Refused by rule 8"), (0, 1, None), (0, 0, "why")):
            with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
                con.execute("INSERT INTO context_reads (project, window_id, kind, target, tool, in_set, chars, "
                            "read_at, refused, refusal) VALUES ('alpha', 'w0000000000001', 'code', '.env', "
                            "'read_code', 0, ?, 'now', ?, ?)", (chars, refused, refusal))
    finally:
        con.close()


def test_a_failed_v10_migration_leaves_the_file_at_v9(v9, monkeypatch) -> None:
    before, ctx_before, ddl = dump(v9), _context_rows(v9), all_table_sql(v9)
    real_connect = sqlite3.connect

    class _Fails(sqlite3.Connection):
        def execute(self, sql, *args):
            if sql.strip().startswith("ALTER TABLE context_reads ADD COLUMN refusal"):
                raise sqlite3.OperationalError("injected: disk I/O error")
            return super().execute(sql, *args)

    monkeypatch.setattr(queue.sqlite3, "connect", lambda *a, **k: real_connect(*a, factory=_Fails, **k))
    with pytest.raises(sqlite3.OperationalError, match="injected"):
        queue.connect()
    monkeypatch.setattr(queue.sqlite3, "connect", real_connect)
    assert dump(v9) == before and all_table_sql(v9) == ddl and _context_rows(v9) == ctx_before


# v10 → v11 (commit 16b): the picker's tables. Tables added, nothing rebuilt. ---------------------------------------

@pytest.fixture
def v10(state_root, monkeypatch):
    monkeypatch.setattr(queue, "_reconciling", True)
    build_queue(queue.queue_path(), 10, proposals=sample_proposals((*V3_STATUSES, "superseded")))
    return queue.queue_path()


V19_OBJECTS = {"plan_lints"}
V20_OBJECTS = {"plain_tries", "plannings", "plannings_by_project", "planning_statuses"}
V21_OBJECTS = {"planning_steps", "planning_files", "planning_questions"}
V22_OBJECTS = {"planning_objections"}
V23_OBJECTS = {"cleared"}
V25_OBJECTS = {"version_says", "version_says_by_project"}
V26_OBJECTS = {"reworks", "item_talk", "item_talk_by_item"}
V28_OBJECTS = {"idea_points", "idea_points_by_project", "idea_looks"}
V24_OBJECTS = {"version_actions", "version_actions_by_project", "version_asks", "version_aside", "version_copies", "version_refused", "version_settings",
               "version_statuses", "ask_statuses"}
V13_OBJECTS = {"messages", "message_kinds", "message_statuses", "messages_by_project", "messages_by_run",
               "items", "item_kinds", "item_statuses", "items_by_project", "briefs", "basis_kinds",
               "note_writes", "note_writes_by_run"}
V14_OBJECTS = {"note_checks", "note_checks_by_note"}
PICK_TABLES = ("context_reasons", "context_picks", "context_pick_statuses")


def test_v10_to_v11_adds_the_picker_tables_and_keeps_every_row(v10) -> None:
    before, plan_before, ctx_before, ddl = dump(v10), _plan_rows(v10), _context_rows(v10), all_table_sql(v10)
    assert len(ctx_before["context_reads"]) == 3 and not any(t in ddl for t in PICK_TABLES)
    with queue.connect() as con:
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        statuses = [r[0] for r in con.execute("SELECT name FROM context_pick_statuses ORDER BY name")]
    after = all_table_sql(v10)
    assert {k: v for k, v in after.items() if k in ddl} == ddl, "no table changes"
    assert set(after) - set(ddl) == {*PICK_TABLES, "context_picks_by_project", *V13_OBJECTS, *V14_OBJECTS, *V19_OBJECTS, *V20_OBJECTS, *V21_OBJECTS, *V22_OBJECTS, *V23_OBJECTS, *V24_OBJECTS, *V25_OBJECTS, *V26_OBJECTS, *V28_OBJECTS}
    assert statuses == sorted(queue.PICK_STATUSES)
    assert _context_rows(v10) == ctx_before and _plan_rows(v10) == plan_before
    assert dump(v10) == {**before, "user_version": queue.SCHEMA_VERSION}


def test_a_failed_v11_migration_leaves_the_file_at_v10(v10, monkeypatch) -> None:
    before, ctx_before, ddl = dump(v10), _context_rows(v10), all_table_sql(v10)
    real_connect = sqlite3.connect

    class _Fails(sqlite3.Connection):
        def execute(self, sql, *args):
            if sql.strip().startswith("CREATE TABLE context_picks"):
                raise sqlite3.OperationalError("injected: disk I/O error")
            return super().execute(sql, *args)

    monkeypatch.setattr(queue.sqlite3, "connect", lambda *a, **k: real_connect(*a, factory=_Fails, **k))
    with pytest.raises(sqlite3.OperationalError, match="injected"):
        queue.connect()
    monkeypatch.setattr(queue.sqlite3, "connect", real_connect)
    assert dump(v10) == before and all_table_sql(v10) == ddl and _context_rows(v10) == ctx_before


# v11 → v12 (commit 18c): two stop reasons. Rows only. ---------------------------------------------------------------

@pytest.fixture
def v11(state_root, monkeypatch):
    monkeypatch.setattr(queue, "_reconciling", True)
    build_queue(queue.queue_path(), 11, proposals=sample_proposals((*V3_STATUSES, "superseded")))
    return queue.queue_path()


def _picks(path):
    con = sqlite3.connect(path)
    try:
        return [con.execute(f"SELECT * FROM {t}").fetchall() for t in ("context_reasons", "context_picks")]
    finally:
        con.close()


def test_v11_to_v12_adds_two_stop_reasons_and_changes_no_table(v11) -> None:
    before, plan_before, ctx_before, picks, ddl = dump(v11), _plan_rows(v11), _context_rows(v11), _picks(v11), \
        all_table_sql(v11)
    assert all(picks)
    with queue.connect() as con:
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert con.execute("SELECT COUNT(*) FROM task_stop_reasons WHERE name = 'integration'").fetchone()[0] == 1
        assert con.execute("SELECT COUNT(*) FROM run_stop_reasons WHERE name = 'needs_revision'").fetchone()[0] == 1
    assert {k: v for k, v in all_table_sql(v11).items() if k not in V13_OBJECTS | V14_OBJECTS | V19_OBJECTS | V20_OBJECTS | V21_OBJECTS | V22_OBJECTS | V23_OBJECTS | V24_OBJECTS | V25_OBJECTS | V26_OBJECTS | V28_OBJECTS} == ddl
    assert (_plan_rows(v11), _context_rows(v11), _picks(v11)) == (plan_before, ctx_before, picks)
    assert dump(v11) == {**before, "user_version": queue.SCHEMA_VERSION}


def test_a_failed_v12_migration_leaves_the_file_at_v11(v11, monkeypatch) -> None:
    before, ddl = dump(v11), all_table_sql(v11)
    real_connect = sqlite3.connect

    class _Fails(sqlite3.Connection):
        def executemany(self, sql, *args):
            if "run_stop_reasons" in sql:
                raise sqlite3.OperationalError("injected: disk I/O error")
            return super().executemany(sql, *args)

    monkeypatch.setattr(queue.sqlite3, "connect", lambda *a, **k: real_connect(*a, factory=_Fails, **k))
    with pytest.raises(sqlite3.OperationalError, match="injected"):
        queue.connect()
    monkeypatch.setattr(queue.sqlite3, "connect", real_connect)
    assert dump(v11) == before and all_table_sql(v11) == ddl


# v12 → v13 (commit 19): messages. Tables added, nothing rebuilt. -----------------------------------------------------

@pytest.fixture
def v12(state_root, monkeypatch):
    monkeypatch.setattr(queue, "_reconciling", True)
    build_queue(queue.queue_path(), 12, proposals=sample_proposals((*V3_STATUSES, "superseded")))
    return queue.queue_path()


def test_v12_to_v13_adds_the_messages_and_keeps_every_row(v12) -> None:
    before, rows, ddl = dump(v12), (_plan_rows(v12), _context_rows(v12), _picks(v12)), all_table_sql(v12)
    with queue.connect() as con:
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    after = all_table_sql(v12)
    assert {k: v for k, v in after.items() if k in ddl} == ddl and set(after) - set(ddl) == V13_OBJECTS | V14_OBJECTS | V19_OBJECTS | V20_OBJECTS | V21_OBJECTS | V22_OBJECTS | V23_OBJECTS | V24_OBJECTS | V25_OBJECTS | V26_OBJECTS | V28_OBJECTS
    assert (_plan_rows(v12), _context_rows(v12), _picks(v12)) == rows
    assert dump(v12) == {**before, "user_version": queue.SCHEMA_VERSION}


def test_a_failed_v13_migration_leaves_the_file_at_v12(v12, monkeypatch) -> None:
    before, ddl = dump(v12), all_table_sql(v12)
    real_connect = sqlite3.connect

    class _Fails(sqlite3.Connection):
        def execute(self, sql, *args):
            if sql.strip().startswith("CREATE INDEX messages_by_run"):
                raise sqlite3.OperationalError("injected: disk I/O error")
            return super().execute(sql, *args)

    monkeypatch.setattr(queue.sqlite3, "connect", lambda *a, **k: real_connect(*a, factory=_Fails, **k))
    with pytest.raises(sqlite3.OperationalError, match="injected"):
        queue.connect()
    monkeypatch.setattr(queue.sqlite3, "connect", real_connect)
    assert dump(v12) == before and all_table_sql(v12) == ddl


# v13 → v14 (commit 21): Mark as checked. A table added, nothing rebuilt. --------------------------------------------

@pytest.fixture
def v13(state_root, monkeypatch):
    monkeypatch.setattr(queue, "_reconciling", True)
    build_queue(queue.queue_path(), 13, proposals=sample_proposals((*V3_STATUSES, "superseded")), extra_sql=(
        "INSERT INTO note_writes SELECT id, 'alpha', 'backend', 'run', NULL, 't1', 'abc', NULL FROM proposals LIMIT 1",))
    return queue.queue_path()


V13_ITEM = "id, project, kind, plan_run, task, ref, summary, options, position, status, claude_why, suggestion, suggested_at, created_at, updated_at"


def _messages(path):
    con = sqlite3.connect(path)
    try:
        return [con.execute(f"SELECT {V13_ITEM if t == 'items' else '*'} FROM {t}").fetchall()
                for t in ("items", "briefs", "messages", "note_writes")]
    finally:
        con.close()


def _but_titles(ddl):
    """v17 (commit 22b) adds one column to items, and nothing else to any table; v19 adds a table of its own; v20 (23d) two columns to items and
    its own tables."""
    return {k: re.sub(r"(?:, (?:title|headline|suggested) TEXT)+\)$", ")", v) if k == "items" else v for k, v in ddl.items() if k not in V19_OBJECTS | V20_OBJECTS | V21_OBJECTS | V22_OBJECTS | V23_OBJECTS | V24_OBJECTS | V25_OBJECTS | V26_OBJECTS | V28_OBJECTS}


def test_v13_to_v14_adds_the_checks_and_keeps_every_row(v13) -> None:
    before, ddl = dump(v13), all_table_sql(v13)
    rows = (_plan_rows(v13), _context_rows(v13), _picks(v13), _messages(v13))
    assert all(_messages(v13))
    with queue.connect() as con:
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    after = _but_titles(all_table_sql(v13))
    assert {k: v for k, v in after.items() if k in ddl} == ddl and set(after) - set(ddl) == V14_OBJECTS
    assert (_plan_rows(v13), _context_rows(v13), _picks(v13), _messages(v13)) == rows
    assert dump(v13) == {**before, "user_version": queue.SCHEMA_VERSION}


def test_a_failed_v14_migration_leaves_the_file_at_v13(v13, monkeypatch) -> None:
    before, ddl = dump(v13), all_table_sql(v13)
    real_connect = sqlite3.connect

    class _Fails(sqlite3.Connection):
        def execute(self, sql, *args):
            if sql.strip().startswith("CREATE INDEX note_checks_by_note"):
                raise sqlite3.OperationalError("injected: disk I/O error")
            return super().execute(sql, *args)

    monkeypatch.setattr(queue.sqlite3, "connect", lambda *a, **k: real_connect(*a, factory=_Fails, **k))
    with pytest.raises(sqlite3.OperationalError, match="injected"):
        queue.connect()
    monkeypatch.setattr(queue.sqlite3, "connect", real_connect)
    assert dump(v13) == before and all_table_sql(v13) == ddl


# v14 → v15 (commit 21a): the item for lint errors only Mohamed can fix. A row in a reference table, nothing else. -----

@pytest.fixture
def v14(state_root, monkeypatch):
    monkeypatch.setattr(queue, "_reconciling", True)
    build_queue(queue.queue_path(), 14, proposals=sample_proposals((*V3_STATUSES, "superseded")), extra_sql=(
        "INSERT INTO note_writes SELECT id, 'alpha', 'backend', 'run', NULL, 't1', 'abc', NULL FROM proposals LIMIT 1",
        "INSERT INTO note_checks SELECT 'alpha', 'concepts/x.md', id, 'abc', 'x' FROM proposals LIMIT 1"))
    return queue.queue_path()


def _kinds(path):
    con = sqlite3.connect(path)
    try:
        return {r[0] for r in con.execute("SELECT name FROM item_kinds")}, con.execute("SELECT * FROM note_checks").fetchall()
    finally:
        con.close()


def test_v14_to_v15_adds_the_lint_item_and_changes_no_table(v14) -> None:
    before, ddl, (kinds, checks) = dump(v14), all_table_sql(v14), _kinds(v14)
    rows = (_plan_rows(v14), _context_rows(v14), _picks(v14), _messages(v14))
    assert "lint" not in kinds and checks
    with queue.connect() as con:
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert _but_titles(all_table_sql(v14)) == ddl and _kinds(v14) == (kinds | {"lint", "cap", "failed", "planning", "planned", "unanswered", "script"}, checks)
    assert (_plan_rows(v14), _context_rows(v14), _picks(v14), _messages(v14)) == rows
    assert dump(v14) == {**before, "user_version": queue.SCHEMA_VERSION}


def test_a_failed_v15_migration_leaves_the_file_at_v14(v14, monkeypatch) -> None:
    before, ddl, kinds = dump(v14), all_table_sql(v14), _kinds(v14)
    real_connect = sqlite3.connect

    class _Fails(sqlite3.Connection):
        def executemany(self, sql, *args):
            if "item_kinds" in sql:
                raise sqlite3.OperationalError("injected: disk I/O error")
            return super().executemany(sql, *args)

    monkeypatch.setattr(queue.sqlite3, "connect", lambda *a, **k: real_connect(*a, factory=_Fails, **k))
    with pytest.raises(sqlite3.OperationalError, match="injected"):
        queue.connect()
    monkeypatch.setattr(queue.sqlite3, "connect", real_connect)
    assert dump(v14) == before and all_table_sql(v14) == ddl and _kinds(v14) == kinds


# v15 → v16 (commit 22.0): the item for work the daily cap stopped. A row in a reference table, nothing else. ---------

def test_v15_to_v16_adds_the_cap_item_and_changes_no_table(state_root, monkeypatch) -> None:
    monkeypatch.setattr(queue, "_reconciling", True)
    build_queue(queue.queue_path(), 15, proposals=sample_proposals((*V3_STATUSES, "superseded")), extra_sql=(
        "INSERT INTO items VALUES ('i9', 'alpha', 'lint', 'lint', NULL, NULL, 'x', '[]', 1, 'open', NULL, NULL, NULL, 'x', 'x')",))
    v15 = queue.queue_path()
    before, ddl, (kinds, _) = dump(v15), all_table_sql(v15), _kinds(v15)
    rows = (_plan_rows(v15), _context_rows(v15), _picks(v15), _messages(v15))
    assert "lint" in kinds and "cap" not in kinds
    with queue.connect() as con:
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert _but_titles(all_table_sql(v15)) == ddl and _kinds(v15)[0] == kinds | {"cap", "failed", "planning", "planned", "unanswered", "script"}
    assert (_plan_rows(v15), _context_rows(v15), _picks(v15), _messages(v15)) == rows
    assert dump(v15) == {**before, "user_version": queue.SCHEMA_VERSION}


# v16 → v17 (commit 22b): what a decision will be called. One column, nothing rebuilt. ---------------------------------

@pytest.fixture
def v16(state_root, monkeypatch):
    monkeypatch.setattr(queue, "_reconciling", True)
    build_queue(queue.queue_path(), 16, proposals=sample_proposals((*V3_STATUSES, "superseded")), extra_sql=(
        "INSERT INTO items VALUES ('i9', 'alpha', 'cap', 'cap', NULL, NULL, 'x', '[]', 1, 'open', NULL, NULL, NULL, 'x', 'x')",))
    return queue.queue_path()


def test_v16_to_v17_adds_the_title_and_keeps_every_row(v16) -> None:
    before, ddl = dump(v16), all_table_sql(v16)
    rows = (_plan_rows(v16), _context_rows(v16), _picks(v16), _messages(v16))
    assert "title" not in ddl["items"] and rows[3][0]
    with queue.connect() as con:
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert {r[0] for r in con.execute("SELECT title FROM items")} == {None}
    after = all_table_sql(v16)
    assert after != ddl and _but_titles(after) == ddl
    assert (_plan_rows(v16), _context_rows(v16), _picks(v16), _messages(v16)) == rows
    assert dump(v16) == {**before, "user_version": queue.SCHEMA_VERSION}


def test_a_failed_v17_migration_leaves_the_file_at_v16(v16, monkeypatch) -> None:
    before, ddl = dump(v16), all_table_sql(v16)
    real_connect = sqlite3.connect

    class _Fails(sqlite3.Connection):
        def execute(self, sql, *args):
            if "PRAGMA foreign_key_check" in sql:  # the column is there by now
                raise sqlite3.OperationalError("injected: disk I/O error")
            return super().execute(sql, *args)

    monkeypatch.setattr(queue.sqlite3, "connect", lambda *a, **k: real_connect(*a, factory=_Fails, **k))
    with pytest.raises(sqlite3.OperationalError, match="injected"):
        queue.connect()
    monkeypatch.setattr(queue.sqlite3, "connect", real_connect)
    assert dump(v16) == before and all_table_sql(v16) == ddl


# v17 → v18 (commit 22e): a run or a task that waits for the project's setup. Two rows in reference tables, nothing else. ----

def test_v17_to_v18_adds_the_setup_stop_and_changes_no_table(state_root, monkeypatch) -> None:
    monkeypatch.setattr(queue, "_reconciling", True)
    build_queue(queue.queue_path(), 17, proposals=sample_proposals((*V3_STATUSES, "superseded")), extra_sql=(
        "INSERT INTO items VALUES ('i9', 'alpha', 'cap', 'cap', NULL, NULL, 'x', '[]', 1, 'open', NULL, NULL, NULL, 'x', 'x', 'A title')",))
    v17 = queue.queue_path()

    def reasons() -> tuple[set[str], set[str]]:
        with sqlite3.connect(v17) as con:
            return tuple({r[0] for r in con.execute(f"SELECT name FROM {t}")} for t in ("task_stop_reasons", "run_stop_reasons"))

    before, ddl, rows, had = dump(v17), all_table_sql(v17), (_plan_rows(v17), _context_rows(v17), _picks(v17), _messages(v17)), reasons()
    assert not any("setup" in r for r in had)
    with queue.connect() as con:
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert _but_titles(all_table_sql(v17)) == _but_titles(ddl) and all(b > a and "setup" in b for a, b in zip(had, reasons()))
    assert (_plan_rows(v17), _context_rows(v17), _picks(v17), _messages(v17)) == rows
    assert dump(v17) == {**before, "user_version": queue.SCHEMA_VERSION}


# v18 → v19 (commit 23.0): what lint said of a finished plan. A table added, nothing rebuilt. ---------------------------

@pytest.fixture
def v18(state_root, monkeypatch) -> Path:
    monkeypatch.setattr(queue, "_reconciling", True)
    build_queue(queue.queue_path(), 18, proposals=sample_proposals((*V3_STATUSES, "superseded")))
    return queue.queue_path()


def test_v18_to_v19_adds_the_lint_table_and_keeps_every_row(v18) -> None:
    before, ddl, rows = dump(v18), all_table_sql(v18), (_plan_rows(v18), _context_rows(v18), _picks(v18), _messages(v18))
    assert all(rows)
    with queue.connect() as con:
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    after = all_table_sql(v18)
    assert _but_titles(after) == _but_titles(ddl) and set(after) - set(ddl) == V19_OBJECTS | V20_OBJECTS | V21_OBJECTS | V22_OBJECTS | V23_OBJECTS | V24_OBJECTS | V25_OBJECTS | V26_OBJECTS | V28_OBJECTS
    assert (_plan_rows(v18), _context_rows(v18), _picks(v18), _messages(v18)) == rows
    assert dump(v18) == {**before, "user_version": queue.SCHEMA_VERSION}


def test_a_failed_v19_migration_leaves_the_file_at_v18(v18, monkeypatch) -> None:
    before, ddl = dump(v18), all_table_sql(v18)
    real_connect = sqlite3.connect

    class _Fails(sqlite3.Connection):
        def execute(self, sql, *args):
            if "PRAGMA foreign_key_check" in sql:  # the table is there by now
                raise sqlite3.OperationalError("injected: disk I/O error")
            return super().execute(sql, *args)

    monkeypatch.setattr(queue.sqlite3, "connect", lambda *a, **k: real_connect(*a, factory=_Fails, **k))
    with pytest.raises(sqlite3.OperationalError, match="injected"):
        queue.connect()
    monkeypatch.setattr(queue.sqlite3, "connect", real_connect)
    assert dump(v18) == before and all_table_sql(v18) == ddl


# v19 → v20 (commit 23d): a headline and a suggestion for his items, what was sent back for not being plain, and what he asked Claude to plan. -----

@pytest.fixture
def v19(state_root, monkeypatch) -> Path:
    monkeypatch.setattr(queue, "_reconciling", True)
    build_queue(queue.queue_path(), 19, proposals=sample_proposals((*V3_STATUSES, "superseded")), extra_sql=(
        f"INSERT INTO items ({V13_ITEM}, title) VALUES ('i9', 'alpha', 'decision', NULL, 't1', NULL, 'Which one?', '[]', 1, 'open', NULL, NULL, NULL, 'x', 'x', 'T')",))
    return queue.queue_path()


def test_v19_to_v20_adds_the_plain_words_and_keeps_every_row(v19) -> None:
    before, ddl, rows = dump(v19), all_table_sql(v19), (_plan_rows(v19), _context_rows(v19), _picks(v19), _messages(v19))
    assert all(rows) and "failed" not in _kinds(v19)[0] and "headline" not in ddl["items"]
    with queue.connect() as con:
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert {tuple(r) for r in con.execute("SELECT headline, suggested FROM items")} == {(None, None)}
        assert {r[0] for r in con.execute("SELECT name FROM planning_statuses")} == set(queue.PLANNING_STATUSES)
    after = all_table_sql(v19)
    assert {k: v for k, v in after.items() if k in ddl and k != "items"} == {k: v for k, v in ddl.items() if k != "items"}
    assert set(after) - set(ddl) == V20_OBJECTS | V21_OBJECTS | V22_OBJECTS | V23_OBJECTS | V24_OBJECTS | V25_OBJECTS | V26_OBJECTS | V28_OBJECTS and "failed" in _kinds(v19)[0]
    assert (_plan_rows(v19), _context_rows(v19), _picks(v19), _messages(v19)) == rows
    assert dump(v19) == {**before, "user_version": queue.SCHEMA_VERSION}


def test_a_failed_v20_migration_leaves_the_file_at_v19(v19, monkeypatch) -> None:
    before, ddl, kinds = dump(v19), all_table_sql(v19), _kinds(v19)
    real_connect = sqlite3.connect

    class _Fails(sqlite3.Connection):
        def execute(self, sql, *args):
            if "PRAGMA foreign_key_check" in sql:
                raise sqlite3.OperationalError("injected: disk I/O error")
            return super().execute(sql, *args)

    monkeypatch.setattr(queue.sqlite3, "connect", lambda *a, **k: real_connect(*a, factory=_Fails, **k))
    with pytest.raises(sqlite3.OperationalError, match="injected"):
        queue.connect()
    monkeypatch.setattr(queue.sqlite3, "connect", real_connect)
    assert dump(v19) == before and all_table_sql(v19) == ddl and _kinds(v19) == kinds


# v20 → v21 (commit 23e): the conversation a plan is written in. Columns and tables only. ----------------------------------------------------------

@pytest.fixture
def v20(state_root, monkeypatch) -> Path:
    monkeypatch.setattr(queue, "_reconciling", True)
    build_queue(queue.queue_path(), 20, proposals=sample_proposals((*V3_STATUSES, "superseded")), extra_sql=(
        "INSERT INTO plannings VALUES ('p1', 'alpha', NULL, 'A map.', 'waiting', NULL, 'x', 'x')",))
    return queue.queue_path()


def test_v20_to_v21_adds_the_conversation_and_keeps_every_row(v20) -> None:
    before, ddl = dump(v20), all_table_sql(v20)
    assert "planning" not in _kinds(v20)[0]
    with queue.connect() as con:
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert {r[0] for r in con.execute("SELECT name FROM planning_statuses")} == set(queue.PLANNING_STATUSES)
    after = all_table_sql(v20)
    assert {k: v for k, v in after.items() if k in ddl and k != "plannings"} == {k: v for k, v in ddl.items() if k != "plannings"}
    assert set(after) - set(ddl) == V21_OBJECTS | V22_OBJECTS | V23_OBJECTS | V24_OBJECTS | V25_OBJECTS | V26_OBJECTS | V28_OBJECTS and {"planning", "planned"} <= _kinds(v20)[0]
    (kept,) = planning.waiting("alpha")
    assert (kept.id, kept.words, kept.status, kept.rounds, kept.not_settled) == ("p1", "A map.", "waiting", 0, [])
    assert dump(v20) == {**before, "user_version": queue.SCHEMA_VERSION}


def test_a_failed_v21_migration_leaves_the_file_at_v20(v20, monkeypatch) -> None:
    before, ddl, kinds = dump(v20), all_table_sql(v20), _kinds(v20)
    real_connect = sqlite3.connect

    class _Fails(sqlite3.Connection):
        def execute(self, sql, *args):
            if "PRAGMA foreign_key_check" in sql:
                raise sqlite3.OperationalError("injected: disk I/O error")
            return super().execute(sql, *args)

    monkeypatch.setattr(queue.sqlite3, "connect", lambda *a, **k: real_connect(*a, factory=_Fails, **k))
    with pytest.raises(sqlite3.OperationalError, match="injected"):
        queue.connect()
    monkeypatch.setattr(queue.sqlite3, "connect", real_connect)
    assert dump(v20) == before and all_table_sql(v20) == ddl and _kinds(v20) == kinds


# v21 → v22 (commit 24.0): what the orchestrator objected to. One table, and one row in a reference table. ---------------------------------------

@pytest.fixture
def v21(state_root, monkeypatch) -> Path:
    monkeypatch.setattr(queue, "_reconciling", True)
    build_queue(queue.queue_path(), 21, proposals=sample_proposals((*V3_STATUSES, "superseded")), extra_sql=(
        "INSERT INTO plannings (id, project, words, status, created_at, updated_at, rounds) VALUES ('p1', 'alpha', 'A map.', 'paused', 'x', 'x', 2)",))
    return queue.queue_path()


def test_v21_to_v22_adds_the_objections_and_keeps_every_row(v21) -> None:
    before, ddl = dump(v21), all_table_sql(v21)
    assert "unanswered" not in _kinds(v21)[0]
    with queue.connect() as con:
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    after = all_table_sql(v21)
    assert {k: v for k, v in after.items() if k in ddl} == ddl and set(after) - set(ddl) == V22_OBJECTS | V23_OBJECTS | V24_OBJECTS | V25_OBJECTS | V26_OBJECTS | V28_OBJECTS and "unanswered" in _kinds(v21)[0]
    (kept,) = planning.waiting("alpha")
    assert (kept.id, kept.rounds, planning.objections("p1")) == ("p1", 2, [])
    assert dump(v21) == {**before, "user_version": queue.SCHEMA_VERSION}


def test_a_failed_v22_migration_leaves_the_file_at_v21(v21, monkeypatch) -> None:
    before, ddl, kinds = dump(v21), all_table_sql(v21), _kinds(v21)
    real_connect = sqlite3.connect

    class _Fails(sqlite3.Connection):
        def execute(self, sql, *args):
            if "PRAGMA foreign_key_check" in sql:
                raise sqlite3.OperationalError("injected: disk I/O error")
            return super().execute(sql, *args)

    monkeypatch.setattr(queue.sqlite3, "connect", lambda *a, **k: real_connect(*a, factory=_Fails, **k))
    with pytest.raises(sqlite3.OperationalError, match="injected"):
        queue.connect()
    monkeypatch.setattr(queue.sqlite3, "connect", real_connect)
    assert dump(v21) == before and all_table_sql(v21) == ddl and _kinds(v21) == kinds


# v22 → v23 (commit 24a): what he pressed "Got it" on. One table. ------------------------------------------------------------------------------

@pytest.fixture
def v22(state_root, monkeypatch) -> Path:
    monkeypatch.setattr(queue, "_reconciling", True)
    build_queue(queue.queue_path(), 22, proposals=sample_proposals((*V3_STATUSES, "superseded")), extra_sql=(
        "INSERT INTO plannings (id, project, words, status, created_at, updated_at, rounds) VALUES ('p1', 'alpha', 'A map.', 'paused', 'x', 'x', 2)",
        "INSERT INTO planning_objections VALUES ('p1', 'o1', 'test', 'a quote', 'asked: a map', 'd', 'p', 'raised', NULL, NULL, 'x')"))
    return queue.queue_path()


def test_v22_to_v23_adds_what_he_cleared_and_keeps_every_row(v22) -> None:
    before, ddl = dump(v22), all_table_sql(v22)
    with queue.connect() as con:
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    after = all_table_sql(v22)
    assert {k: v for k, v in after.items() if k in ddl} == ddl and set(after) - set(ddl) == V23_OBJECTS | V24_OBJECTS | V25_OBJECTS | V26_OBJECTS | V28_OBJECTS
    assert [o.id for o in planning.objections("p1")] == ["o1"]
    assert dump(v22) == {**before, "user_version": queue.SCHEMA_VERSION}


def test_a_failed_v23_migration_leaves_the_file_at_v22(v22, monkeypatch) -> None:
    before, ddl = dump(v22), all_table_sql(v22)
    real_connect = sqlite3.connect

    class _Fails(sqlite3.Connection):
        def execute(self, sql, *args):
            if "PRAGMA foreign_key_check" in sql:
                raise sqlite3.OperationalError("injected: disk I/O error")
            return super().execute(sql, *args)

    monkeypatch.setattr(queue.sqlite3, "connect", lambda *a, **k: real_connect(*a, factory=_Fails, **k))
    with pytest.raises(sqlite3.OperationalError, match="injected"):
        queue.connect()
    monkeypatch.setattr(queue.sqlite3, "connect", real_connect)
    assert dump(v22) == before and all_table_sql(v22) == ddl


@pytest.mark.as_shipped
def test_v23_to_v24_adds_the_versions_and_work_from_before_waits_for_him(v22) -> None:
    """★ What was finished by then is never added by itself (commit 25.0): the moment it was here is written down once."""
    from daedalus.core import versions

    queue.connect().close()
    first = versions.since()
    queue.connect().close()
    assert versions.since() == first and set(V24_OBJECTS) <= set(all_table_sql(v22))
    assert versions.setting("alpha", "finished") == "add" and versions.actions("alpha") == []


def test_v24_to_v25_adds_the_conversation_and_keeps_every_row(v22) -> None:
    """Commit 25a: what was said on the Versions page. One table, and nothing else changes."""
    from daedalus.core import versions

    queue.connect().close()
    with closing(sqlite3.connect(v22)) as con:
        for name in V25_OBJECTS | V26_OBJECTS | V28_OBJECTS:
            con.execute(f"DROP {'INDEX' if '_by_' in name else 'TABLE'} IF EXISTS {name}")
        con.execute("PRAGMA user_version = 24")
        con.commit()
    before = {k: v for k, v in all_table_sql(v22).items() if k not in V25_OBJECTS | V26_OBJECTS | V28_OBJECTS}
    since = sqlite3.connect(v22).execute("SELECT value FROM version_settings WHERE name = 'since'").fetchone()
    versions.say("alpha", versions.IT, "Here it is.", mark="m")
    assert [s.text for s in versions.said("alpha")] == ["Here it is."] and versions.told_about("alpha", "m")
    after = all_table_sql(v22)
    assert {k: v for k, v in after.items() if k in before} == before and set(after) - set(before) == V25_OBJECTS | V26_OBJECTS | V28_OBJECTS
    assert (versions.since(),) == since


def test_v25_to_v26_adds_the_talk_and_the_other_ways_and_keeps_every_row(v22) -> None:
    """Commit 25c: what was said about an open decision, and the plans that went on another way. Nothing else changes."""
    from daedalus.core import items, rework

    queue.connect().close()
    with closing(sqlite3.connect(v22)) as con:
        for name in sorted(V26_OBJECTS | V28_OBJECTS, reverse=True):
            con.execute(f"DROP {'INDEX' if '_by_' in name else 'TABLE'} IF EXISTS {name}")
        con.execute("PRAGMA user_version = 25")
        con.commit()
    before, rows = all_table_sql(v22), dump(v22)
    i = items.add("alpha", items.LINT, "alpha")
    items.say(i.id, "him", "What does that mean?")
    assert [t.text for t in items.talk(i.id)] == ["What does that mean?"] and rework.all_of("alpha") == []
    after = all_table_sql(v22)
    assert {k: v for k, v in after.items() if k in before} == before and set(after) - set(before) == V26_OBJECTS | V28_OBJECTS
    assert dump(v22)["user_version"] == queue.SCHEMA_VERSION > 25 and rows["user_version"] == 25


def test_v26_to_v27_adds_the_script_item_and_changes_no_table(v22) -> None:
    """Commit 26a: a package that wants to run its own program waits for him."""
    queue.connect().close()
    with closing(sqlite3.connect(v22)) as con:
        con.execute("DELETE FROM item_kinds WHERE name = 'script'")
        _without_the_idea(con)
        con.execute("PRAGMA user_version = 26")
        con.commit()
    before, rows, kinds = all_table_sql(v22), dump(v22), _kinds(v22)[0]
    assert "script" not in kinds
    queue.connect().close()
    assert {k: v for k, v in all_table_sql(v22).items() if k not in V28_OBJECTS} == before and _kinds(v22)[0] == kinds | {"script"}
    assert dump(v22) == {**rows, "user_version": queue.SCHEMA_VERSION}


def _without_the_idea(con) -> None:
    for name in ("idea_points_by_project", "idea_points", "idea_looks"):
        con.execute(f"DROP {'INDEX' if '_by_' in name else 'TABLE'} IF EXISTS {name}")
    con.execute("DELETE FROM basis_kinds WHERE name = 'idea'")


def test_v27_to_v28_adds_what_his_idea_leaves_open_and_keeps_every_row(v22) -> None:
    """Commit 26c: what's still open in his idea, and an answer that rests on it."""
    from daedalus.core import idea

    queue.connect().close()
    with closing(sqlite3.connect(v22)) as con:
        _without_the_idea(con)
        con.execute("PRAGMA user_version = 27")
        con.commit()
    before, rows = all_table_sql(v22), dump(v22)
    assert idea.points("alpha") == []
    after = all_table_sql(v22)
    assert {k: v for k, v in after.items() if k in before} == before and set(after) - set(before) == V28_OBJECTS
    assert dump(v22) == {**rows, "user_version": queue.SCHEMA_VERSION}
    with closing(sqlite3.connect(v22)) as con:
        assert con.execute("SELECT count(*) FROM basis_kinds WHERE name = 'idea'").fetchone() == (1,)
