"""Queue files at older schema versions, for migration tests (commit 11 follow-up A4; reused by commit 12's v5).

The DDL here is a frozen copy of what each version shipped, never derived from
the current code, so a change to queue.py can't quietly change the "old" file a
migration test starts from.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

V3_PROPOSALS = """
CREATE TABLE proposals (
    id            TEXT PRIMARY KEY,
    vault         TEXT NOT NULL,
    rel_path      TEXT NOT NULL,
    kind          TEXT NOT NULL CHECK (kind IN ('create', 'edit')),
    content       TEXT NOT NULL,
    base_sha256   TEXT,
    base_content  TEXT,
    source        TEXT NOT NULL CHECK (source IN ('deepseek', 'claude', 'human')),
    summary       TEXT NOT NULL,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL,
    status        TEXT NOT NULL
                  CHECK (status IN ('pending', 'applying', 'applied', 'rejected', 'stale', 'failed')),
    status_reason TEXT,
    commit_sha    TEXT,
    target_path   TEXT,
    repo_path     TEXT,
    base_head     TEXT
)"""
V4_PROPOSALS = V3_PROPOSALS.replace("'stale', 'failed')", "'stale', 'failed',\n'superseded')")
CHANGESETS = (
    """CREATE TABLE changesets (
        id            TEXT PRIMARY KEY,
        repo_path     TEXT NOT NULL,
        base_head     TEXT,
        summary       TEXT NOT NULL,
        status        TEXT NOT NULL CHECK (status IN ('applying', 'applied', 'failed')),
        status_reason TEXT,
        commit_sha    TEXT,
        created_at    TEXT NOT NULL,
        updated_at    TEXT NOT NULL
    )""",
    """CREATE TABLE changeset_paths (
        changeset_id  TEXT NOT NULL REFERENCES changesets (id),
        seq           INTEGER NOT NULL,
        target_path   TEXT NOT NULL,
        prior         BLOB,
        prior_mode    INTEGER,
        new           BLOB,
        staged        INTEGER NOT NULL,
        PRIMARY KEY (changeset_id, seq)
    )""",
)
INDEX = "CREATE INDEX proposals_by_status ON proposals (status, vault, id)"

_REASONS = ("'question', 'checkin', 'daily_cap', 'interrupted', 'preflight', 'max_iterations', 'budget', "
            "'honest_done_refused'")
_RUN_STATUSES = "'pending', 'running', 'done', 'stopped', 'failed'"
V5_PLAN_RUNS = (
    f"""CREATE TABLE plan_runs (
        id             TEXT PRIMARY KEY,
        plan_change_id TEXT NOT NULL,
        project        TEXT NOT NULL,
        slug           TEXT NOT NULL,
        version        INTEGER NOT NULL,
        branch         TEXT NOT NULL,
        worktree_path  TEXT NOT NULL,
        wt_slug        TEXT NOT NULL,
        status         TEXT NOT NULL CHECK (status IN ({_RUN_STATUSES})),
        stop_reason    TEXT CHECK (stop_reason IS NULL OR stop_reason IN ({_REASONS})),
        stop_text      TEXT,
        started_at     TEXT NOT NULL,
        ended_at       TEXT,
        updated_at     TEXT NOT NULL
    )""",
    "CREATE INDEX plan_runs_by_plan ON plan_runs (project, plan_change_id)",
    f"""CREATE TABLE plan_tasks (
        plan_run_id  TEXT NOT NULL REFERENCES plan_runs (id),
        task_id      TEXT NOT NULL,
        idx          INTEGER NOT NULL,
        summary      TEXT NOT NULL,
        status       TEXT NOT NULL CHECK (status IN ({_RUN_STATUSES})),
        stop_reason  TEXT CHECK (stop_reason IS NULL OR stop_reason IN ({_REASONS})),
        run_id       TEXT,
        base         TEXT,
        baseline     TEXT,
        iterations   INTEGER NOT NULL DEFAULT 0,
        cost_usd     REAL NOT NULL DEFAULT 0,
        text         TEXT,
        started_at   TEXT,
        ended_at     TEXT,
        PRIMARY KEY (plan_run_id, task_id)
    )""",
)
SAMPLE_PLAN_ROWS = (
    "INSERT INTO plan_runs VALUES ('pr000000000001', '0000000000p001', 'alpha', 'mathx', 2, 'agent/plan-mathx-v2', "
    "'/wt/a', 'plan-mathx-v2', 'done', NULL, NULL, '2026-11-27T01:00:00+00:00', '2026-11-27T02:00:00+00:00', "
    "'2026-11-27T02:00:00+00:00')",
    "INSERT INTO plan_runs VALUES ('pr000000000002', '0000000000p002', 'alpha', 'cli', 1, 'agent/plan-cli-v1', '/wt/b', "
    "'plan-cli-v1', 'stopped', 'question', 't1: asked q-x', '2026-11-27T03:00:00+00:00', NULL, "
    "'2026-11-27T03:30:00+00:00')",
    "INSERT INTO plan_runs VALUES ('pr000000000003', '0000000000p003', 'beta', 'io', 1, 'agent/plan-io-v1', '/wt/c', "
    "'plan-io-v1', 'failed', 'preflight', 't1: red test already passes', '2026-11-27T04:00:00+00:00', "
    "'2026-11-27T04:01:00+00:00', '2026-11-27T04:01:00+00:00')",
    "INSERT INTO plan_tasks VALUES ('pr000000000001', 't1', 1, 'multiply', 'done', NULL, 'r1', 'abc', "
    "'{\"exit_code\": 1}', 1, 0.0021, NULL, 's', 'e')",
    "INSERT INTO plan_tasks VALUES ('pr000000000001', 't2', 2, 'cli', 'done', NULL, 'r2', 'def', "
    "'{\"empty\": true}', 2, 0.0042, NULL, 's', 'e')",
    "INSERT INTO plan_tasks VALUES ('pr000000000002', 't1', 1, 'cli', 'stopped', 'question', 'r3', 'ghi', NULL, 1, "
    "0.001, 'asked q-x', 's', NULL)",
    "INSERT INTO plan_tasks VALUES ('pr000000000003', 't1', 1, 'io', 'failed', 'preflight', NULL, NULL, NULL, 0, 0, "
    "'red test already passes', NULL, 'e')",
)

_REASONS_V6 = _REASONS + ", 'final_suite'"
V6_PLAN_RUNS = (
    V5_PLAN_RUNS[0].replace(f"IN ({_REASONS})", f"IN ({_REASONS_V6})").replace(
        "updated_at     TEXT NOT NULL\n    )", "updated_at     TEXT NOT NULL,\n        final_output   TEXT\n    )"),
    *V5_PLAN_RUNS[1:],
)
assert "final_output" in V6_PLAN_RUNS[0] and "final_suite" in V6_PLAN_RUNS[0]
SAMPLE_PLAN_ROWS_V6 = tuple(
    sql.replace("'2026-11-27T02:00:00+00:00')", "'2026-11-27T02:00:00+00:00', '3 passed')", 1)
    .replace("'2026-11-27T03:30:00+00:00')", "'2026-11-27T03:30:00+00:00', NULL)", 1)
    .replace("'2026-11-27T04:01:00+00:00', '2026-11-27T04:01:00+00:00')",
             "'2026-11-27T04:01:00+00:00', '2026-11-27T04:01:00+00:00', NULL)", 1)
    if sql.startswith("INSERT INTO plan_runs") else sql for sql in SAMPLE_PLAN_ROWS)

# v7 (commit 12c), written out whole: the last schema with status CHECKs.
V7_PLAN_RUNS = (
    """CREATE TABLE plan_runs (
        id             TEXT PRIMARY KEY,
        plan_change_id TEXT NOT NULL,
        project        TEXT NOT NULL,
        slug           TEXT NOT NULL,
        version        INTEGER NOT NULL,
        branch         TEXT NOT NULL,
        worktree_path  TEXT NOT NULL,
        wt_slug        TEXT NOT NULL,
        status         TEXT NOT NULL CHECK (status IN ('pending', 'running', 'done', 'stopped', 'failed')),
        stop_reason    TEXT CHECK (stop_reason IS NULL OR stop_reason IN ('question', 'checkin', 'daily_cap',
                       'interrupted', 'preflight', 'max_iterations', 'budget', 'honest_done_refused', 'final_suite')),
        stop_text      TEXT,
        started_at     TEXT NOT NULL,
        ended_at       TEXT,
        updated_at     TEXT NOT NULL,
        final_output   TEXT,
        merged_sha     TEXT
    )""",
    "CREATE INDEX plan_runs_by_plan ON plan_runs (project, plan_change_id)",
    """CREATE TABLE plan_tasks (
        plan_run_id   TEXT NOT NULL REFERENCES plan_runs (id),
        task_id       TEXT NOT NULL,
        idx           INTEGER NOT NULL,
        summary       TEXT NOT NULL,
        status        TEXT NOT NULL CHECK (status IN ('pending', 'running', 'done', 'stopped', 'failed',
                      'satisfied_at_base')),
        stop_reason   TEXT CHECK (stop_reason IS NULL OR stop_reason IN ('question', 'checkin', 'daily_cap',
                      'interrupted', 'preflight', 'max_iterations', 'budget', 'honest_done_refused')),
        run_id        TEXT,
        base          TEXT,
        baseline      TEXT,
        iterations    INTEGER NOT NULL DEFAULT 0,
        cost_usd      REAL NOT NULL DEFAULT 0,
        text          TEXT,
        started_at    TEXT,
        ended_at      TEXT,
        batches       TEXT,
        satisfied_sha TEXT,
        PRIMARY KEY (plan_run_id, task_id)
    )""",
)
SAMPLE_PLAN_ROWS_V7 = (
    *(sql.replace("'3 passed')", "'3 passed', 'abc1234')").replace(", NULL)", ", NULL, NULL)")
      if sql.startswith("INSERT INTO plan_runs") else sql for sql in SAMPLE_PLAN_ROWS_V6 if "plan_runs" in sql[:22]),
    "INSERT INTO plan_tasks VALUES ('pr000000000001', 't1', 1, 'multiply', 'done', NULL, 'r1', 'abc', "
    "'{\"exit_code\": 1}', 1, 0.0021, NULL, 's', 'e', '[{\"stop\": \"done\"}]', NULL)",
    "INSERT INTO plan_tasks VALUES ('pr000000000001', 't2', 2, 'cli', 'satisfied_at_base', NULL, 'r2', 'def', "
    "'{\"empty\": true}', 2, 0.0042, 'it held', 's', 'e', '[]', 'def')",
    "INSERT INTO plan_tasks VALUES ('pr000000000002', 't1', 1, 'cli', 'stopped', 'checkin', 'r3', 'ghi', NULL, 1, "
    "0.001, 'held', 's', NULL, NULL, NULL)",
    "INSERT INTO plan_tasks VALUES ('pr000000000003', 't1', 1, 'io', 'failed', 'preflight', NULL, NULL, NULL, 0, 0, "
    "'red test already passes', NULL, 'e', NULL, NULL)",
)

# v8 (commit 12c follow-ups), written out whole: statuses are reference rows, every status column a foreign key.
V8_REFERENCE = {
    "proposal_statuses": ("pending", "applying", "applied", "rejected", "stale", "failed", "superseded"),
    "changeset_statuses": ("applying", "applied", "failed"),
    "run_statuses": ("pending", "running", "done", "stopped", "failed"),
    "task_statuses": ("pending", "running", "done", "stopped", "failed", "satisfied_at_base"),
    "task_stop_reasons": ("question", "checkin", "daily_cap", "interrupted", "preflight", "max_iterations", "budget",
                          "honest_done_refused"),
    "run_stop_reasons": ("question", "checkin", "daily_cap", "interrupted", "preflight", "max_iterations", "budget",
                         "honest_done_refused", "final_suite"),
}
V8_TABLES = (
    *(f"CREATE TABLE {t} (name TEXT PRIMARY KEY) WITHOUT ROWID" for t in V8_REFERENCE),
    *(f"INSERT INTO {t} (name) VALUES ('{v}')" for t, vs in V8_REFERENCE.items() for v in vs),
    V4_PROPOSALS.replace("CHECK (status IN ('pending', 'applying', 'applied', 'rejected', 'stale', 'failed',\n"
                         "'superseded'))", "REFERENCES proposal_statuses (name)"),
    CHANGESETS[0].replace("CHECK (status IN ('applying', 'applied', 'failed'))", "REFERENCES changeset_statuses (name)"),
    CHANGESETS[1],
    INDEX,
    V7_PLAN_RUNS[0].replace("CHECK (status IN ('pending', 'running', 'done', 'stopped', 'failed'))",
                            "REFERENCES run_statuses (name)")
    .replace("CHECK (stop_reason IS NULL OR stop_reason IN ('question', 'checkin', 'daily_cap',\n"
             "                       'interrupted', 'preflight', 'max_iterations', 'budget', 'honest_done_refused', "
             "'final_suite'))", "REFERENCES run_stop_reasons (name)"),
    V7_PLAN_RUNS[1],
    V7_PLAN_RUNS[2].replace("CHECK (status IN ('pending', 'running', 'done', 'stopped', 'failed',\n"
                            "                      'satisfied_at_base'))", "REFERENCES task_statuses (name)")
    .replace("CHECK (stop_reason IS NULL OR stop_reason IN ('question', 'checkin', 'daily_cap',\n"
             "                      'interrupted', 'preflight', 'max_iterations', 'budget', 'honest_done_refused'))",
             "REFERENCES task_stop_reasons (name)"),
)
assert not any("CHECK (status" in d or "CHECK (stop_reason" in d for d in V8_TABLES), "the frozen v8 DDL is wrong"

# v9 (commit 13), written out whole: v8 plus the context-set tables and their three reference tables.
V9_REFERENCE = {"context_kinds": ("note", "code"), "context_read_tools": ("read_note", "read_code", "read_context"),
                "context_window_openers": ("server_start", "read_context")}
V9_TABLES = (
    *V8_TABLES,
    *(f"CREATE TABLE {t} (name TEXT PRIMARY KEY) WITHOUT ROWID" for t in V9_REFERENCE),
    *(f"INSERT INTO {t} (name) VALUES ('{v}')" for t, vs in V9_REFERENCE.items() for v in vs),
    """CREATE TABLE context_sets (
        project    TEXT NOT NULL,
        name       TEXT NOT NULL,
        entries    TEXT NOT NULL,   -- JSON: [{"kind": "note" | "code", "path": ...}], sorted
        updated_at TEXT NOT NULL,
        PRIMARY KEY (project, name)
    )""",
    """CREATE TABLE context_active (
        project    TEXT PRIMARY KEY,  -- one active set per project
        entries    TEXT NOT NULL,
        name       TEXT,              -- the saved set it was last loaded from or saved as
        updated_at TEXT NOT NULL
    )""",
    """CREATE TABLE context_windows (
        id         TEXT PRIMARY KEY,
        project    TEXT NOT NULL,
        opened_by  TEXT NOT NULL REFERENCES context_window_openers (name),
        opened_at  TEXT NOT NULL,
        pid        INTEGER NOT NULL   -- the daedalus-mcp process the window belongs to
    )""",
    """CREATE TABLE context_reads (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        project    TEXT NOT NULL,
        window_id  TEXT NOT NULL REFERENCES context_windows (id),
        kind       TEXT NOT NULL REFERENCES context_kinds (name),
        target     TEXT NOT NULL,     -- a note as vault:rel_path, or a repo-relative code path
        tool       TEXT NOT NULL REFERENCES context_read_tools (name),
        in_set     INTEGER NOT NULL CHECK (in_set IN (0, 1)),
        reason     TEXT,              -- required (non-empty) when in_set is 0
        chars      INTEGER NOT NULL,  -- characters returned
        read_at    TEXT NOT NULL
    )""",
    "CREATE INDEX context_reads_by_window ON context_reads (project, window_id)",
    "CREATE INDEX context_windows_by_project ON context_windows (project, opened_at)",
)
SAMPLE_CONTEXT_ROWS_V9 = (
    "INSERT INTO context_active VALUES ('alpha', '[{\"kind\": \"code\", \"path\": \"src/a.py\"}]', 'cli', "
    "'2026-11-28T00:00:00+00:00')",
    "INSERT INTO context_sets VALUES ('alpha', 'cli', '[{\"kind\": \"code\", \"path\": \"src/a.py\"}]', "
    "'2026-11-28T00:00:00+00:00')",
    "INSERT INTO context_windows VALUES ('w0000000000001', 'alpha', 'read_context', '2026-11-28T00:00:01+00:00', 42)",
    "INSERT INTO context_reads VALUES (1, 'alpha', 'w0000000000001', 'code', 'src/a.py', 'read_context', 1, NULL, 12, "
    "'2026-11-28T00:00:02+00:00')",
    "INSERT INTO context_reads VALUES (2, 'alpha', 'w0000000000001', 'note', 'alpha:concepts/x.md', 'read_note', 0, "
    "'the spec links it', 30, '2026-11-28T00:00:03+00:00')",
)

# v10 (commit 13 follow-ups), frozen: v9 plus the two refusal columns on context_reads.
V10_TABLES = (
    *V9_TABLES,
    "ALTER TABLE context_reads ADD COLUMN refused INTEGER NOT NULL DEFAULT 0 "
    "CHECK (refused IN (0, 1) AND (refused = 0 OR chars = 0))",
    "ALTER TABLE context_reads ADD COLUMN refusal TEXT CHECK ((refused = 1) = (refusal IS NOT NULL))",
)
_V9_READ_COLUMNS = "(id, project, window_id, kind, target, tool, in_set, reason, chars, read_at)"
SAMPLE_CONTEXT_ROWS_V10 = (
    *(r.replace("INSERT INTO context_reads VALUES", f"INSERT INTO context_reads {_V9_READ_COLUMNS} VALUES")
      for r in SAMPLE_CONTEXT_ROWS_V9),
    "INSERT INTO context_reads VALUES (3, 'alpha', 'w0000000000001', 'code', 'config/.env', 'read_code', 0, NULL, 0, "
    "'2026-11-28T00:00:04+00:00', 1, 'Refused by rule 8')",
)

# v11 (commit 16b), frozen: v10 plus the picker's tables.
V11_TABLES = (
    *V10_TABLES,
    "CREATE TABLE context_pick_statuses (name TEXT PRIMARY KEY) WITHOUT ROWID",
    "INSERT INTO context_pick_statuses VALUES ('proposed'), ('over_cap'), ('applied'), ('undone')",
    """CREATE TABLE context_reasons (
        project    TEXT NOT NULL,
        kind       TEXT NOT NULL REFERENCES context_kinds (name),
        path       TEXT NOT NULL,
        reason     TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        PRIMARY KEY (project, kind, path)
    )""",
    """CREATE TABLE context_picks (
        id         TEXT PRIMARY KEY,
        project    TEXT NOT NULL,
        request    TEXT NOT NULL,     -- what Mohamed asked
        reply      TEXT NOT NULL,     -- what DeepSeek said
        changes    TEXT NOT NULL,     -- JSON: [{"op": "add" | "remove", "kind", "path", "reason"}], checked
        status     TEXT NOT NULL REFERENCES context_pick_statuses (name),
        chars_before INTEGER NOT NULL,
        chars_after  INTEGER NOT NULL,
        before     TEXT,              -- JSON, once applied: the set it replaced (entries, name, reasons), for Undo
        after      TEXT,              -- JSON, once applied: the set it made, so Undo refuses if it changed since
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )""",
    "CREATE INDEX context_picks_by_project ON context_picks (project, created_at)",
)
SAMPLE_PICK_ROWS_V11 = (
    "INSERT INTO context_reasons VALUES ('alpha', 'code', 'src/a.py', 'the CLI', '2026-12-01T00:00:00+00:00')",
    "INSERT INTO context_picks VALUES ('p000000000001', 'alpha', 'the CLI', 'Added it.', '[]', 'applied', 0, 12, "
    "'{}', '{}', '2026-12-01T00:00:00+00:00', '2026-12-01T00:00:00+00:00')",
)

# v12 (commit 18c), frozen: v11 with two more stop reasons.
V12_TABLES = (*V11_TABLES, "INSERT INTO task_stop_reasons VALUES ('integration')",
              "INSERT INTO run_stop_reasons VALUES ('needs_revision')")

# v13 (commit 19), frozen: v12 plus the messages, the items and the notes agents wrote.
V13_TABLES = (
    *V12_TABLES,
    "CREATE TABLE message_kinds (name TEXT PRIMARY KEY) WITHOUT ROWID",
    "INSERT INTO message_kinds VALUES ('ask'), ('tell')",
    "CREATE TABLE message_statuses (name TEXT PRIMARY KEY) WITHOUT ROWID",
    "INSERT INTO message_statuses VALUES ('open'), ('passed'), ('waiting'), ('answered'), ('closed'), ('sent')",
    "CREATE TABLE basis_kinds (name TEXT PRIMARY KEY) WITHOUT ROWID",
    "INSERT INTO basis_kinds VALUES ('plan'), ('decision'), ('practice'), ('fact')",
    "CREATE TABLE item_kinds (name TEXT PRIMARY KEY) WITHOUT ROWID",
    "INSERT INTO item_kinds VALUES ('decision'), ('practice'), ('merge'), ('checkin')",
    "CREATE TABLE item_statuses (name TEXT PRIMARY KEY) WITHOUT ROWID",
    "INSERT INTO item_statuses VALUES ('open'), ('done'), ('gone')",
    """CREATE TABLE items (
        id           TEXT PRIMARY KEY,
        project      TEXT NOT NULL,
        kind         TEXT NOT NULL REFERENCES item_kinds (name),
        plan_run     TEXT,
        task         TEXT,
        ref          TEXT,          -- a practice's proposal, a merge's plan run, a check-in's prompt
        summary      TEXT,          -- the orchestrator's words, beside the facts and never instead of them
        options      TEXT NOT NULL, -- JSON: answers the orchestrator suggests
        position     INTEGER NOT NULL,
        status       TEXT NOT NULL REFERENCES item_statuses (name),
        claude_why   TEXT,          -- saved for Claude, and why
        suggestion   TEXT,          -- Claude's; never an answer by itself
        suggested_at TEXT,
        created_at   TEXT NOT NULL,
        updated_at   TEXT NOT NULL
    )""",
    "CREATE INDEX items_by_project ON items (project, status)",
    """CREATE TABLE note_writes (        -- a working note an agent wrote without a click (core.freenotes)
        change_id    TEXT PRIMARY KEY REFERENCES proposals (id),
        project      TEXT NOT NULL,
        role         TEXT NOT NULL,
        run_id       TEXT NOT NULL,     -- what its limit is counted over: a task's run
        plan_run     TEXT,
        task         TEXT,
        after_sha256 TEXT NOT NULL,
        undone_at    TEXT
    )""",
    "CREATE INDEX note_writes_by_run ON note_writes (run_id)",
    "CREATE TABLE briefs (plan_run TEXT PRIMARY KEY, text TEXT NOT NULL, updated_at TEXT NOT NULL)",
    """CREATE TABLE messages (
        id          TEXT PRIMARY KEY,
        project     TEXT NOT NULL,
        plan_run    TEXT,
        run_id      TEXT NOT NULL,     -- the asker's coding-loop run: its budget pays for the answer
        task        TEXT,
        attempt     INTEGER NOT NULL,  -- the asker's try
        origin      TEXT NOT NULL,     -- a wikilink to the plan or goal it came from
        kind        TEXT NOT NULL REFERENCES message_kinds (name),
        asker       TEXT NOT NULL,
        asked       TEXT NOT NULL,
        text        TEXT NOT NULL,
        about       TEXT NOT NULL,     -- JSON: the files and notes it names
        status      TEXT NOT NULL REFERENCES message_statuses (name),
        passed_why  TEXT,              -- why the one it was sent to didn't answer it
        answer      TEXT,
        answered_by TEXT,
        basis       TEXT,              -- what the answer rests on
        basis_kind  TEXT REFERENCES basis_kinds (name),
        item        TEXT REFERENCES items (id),  -- the one Mohamed has it in
        corrected   TEXT,              -- a wikilink to the decision that corrects the answer
        cost_usd    REAL NOT NULL,     -- the answering calls
        seen        INTEGER NOT NULL CHECK (seen IN (0, 1)),
        created_at  TEXT NOT NULL,
        updated_at  TEXT NOT NULL,
        CHECK ((status = 'answered') = (answer IS NOT NULL))
    )""",
    "CREATE INDEX messages_by_project ON messages (project, id)",
    "CREATE INDEX messages_by_run ON messages (run_id, attempt)",
)
# v14 (commit 21.0), frozen: v13 plus Mark as checked.
V14_TABLES = (
    *V13_TABLES,
    """CREATE TABLE note_checks (
        project    TEXT NOT NULL,
        rel_path   TEXT NOT NULL,
        upto       TEXT NOT NULL REFERENCES note_writes (change_id),
        sha256     TEXT NOT NULL,
        checked_at TEXT NOT NULL
    )""",
    "CREATE INDEX note_checks_by_note ON note_checks (project, rel_path)",
)
# v15 (commit 21a), frozen: v14 plus the item kind for lint errors.
V15_TABLES = (*V14_TABLES, "INSERT INTO item_kinds VALUES ('lint')")
# v16 (commit 22.0), frozen: v15 plus the item kind for the daily cap.
V16_TABLES = (*V15_TABLES, "INSERT INTO item_kinds VALUES ('cap')")
# v17 (commit 22b), frozen: v16 plus what a decision will be called.
V17_TABLES = (*V16_TABLES, "ALTER TABLE items ADD COLUMN title TEXT")
# v18 (commit 22e), frozen: v17 plus the stop for a project that isn't ready.
V18_TABLES = (*V17_TABLES, "INSERT INTO task_stop_reasons VALUES ('setup')", "INSERT INTO run_stop_reasons VALUES ('setup')")
V19_TABLES = (*V18_TABLES, """CREATE TABLE plan_lints (
        plan_run TEXT PRIMARY KEY REFERENCES plan_runs (id),
        found    INTEGER NOT NULL,  -- errors the plan had added, before they went back to their agents
        left     TEXT NOT NULL,     -- JSON: the ones still there
        problem  TEXT,              -- why it couldn't be checked
        at       TEXT NOT NULL
    )""")
# v20 (commit 23d), frozen: v19 plus the plain words, and what he asked Claude to plan.
V20_TABLES = (*V19_TABLES, "INSERT INTO item_kinds VALUES ('failed')",
    "CREATE TABLE planning_statuses (name TEXT PRIMARY KEY) WITHOUT ROWID",
    "INSERT INTO planning_statuses VALUES ('waiting'), ('done'), ('dropped')",
    "ALTER TABLE items ADD COLUMN headline TEXT",   # the question or the problem itself; summary is why he's asked
    "ALTER TABLE items ADD COLUMN suggested TEXT",  # JSON: {option, why, basis, ref}, its basis checked
    """CREATE TABLE plain_tries (
        what      TEXT PRIMARY KEY,
        n         INTEGER NOT NULL,  -- texts sent back because he couldn't have read them
        fields    INTEGER NOT NULL,  -- what was wrong in them, altogether
        templated INTEGER NOT NULL,  -- fields made from the records in the end
        open      INTEGER NOT NULL,  -- 0 once a text was taken
        at        TEXT NOT NULL
    )""",
    """CREATE TABLE plannings (
        id         TEXT PRIMARY KEY,
        project    TEXT NOT NULL,
        plan       TEXT,          -- the plan to change, <slug>-v<N>; NULL for a new one
        words      TEXT NOT NULL, -- his own
        status     TEXT NOT NULL REFERENCES planning_statuses (name),
        made       TEXT,          -- the plan that came of it
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )""",
    "CREATE INDEX plannings_by_project ON plannings (project, status)",
)
# v21 (commit 23e), frozen: v20 plus the conversation a plan is written in.
V21_TABLES = (*V20_TABLES, "INSERT INTO item_kinds VALUES ('planning'), ('planned')",
    "INSERT INTO planning_statuses VALUES ('planning'), ('paused')",
    "ALTER TABLE plannings ADD COLUMN claude TEXT",          # Claude's session id, to go on with
    "ALTER TABLE plannings ADD COLUMN model TEXT",           # the model that wrote the plan, as its start-up message says
    "ALTER TABLE plannings ADD COLUMN rounds INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE plannings ADD COLUMN pauses INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE plannings ADD COLUMN paused_for TEXT",      # why it stopped: a key of describe.PLANNING_PAUSED
    "ALTER TABLE plannings ADD COLUMN paused_text TEXT",     # what was said about it, for "More detail"
    "ALTER TABLE plannings ADD COLUMN until TEXT",           # when Claude says it can go on
    "ALTER TABLE plannings ADD COLUMN held_by TEXT",         # the daedalus process Claude runs under
    "ALTER TABLE plannings ADD COLUMN unsettled TEXT NOT NULL DEFAULT '[]'",  # what the two didn't agree on, for the top of the plan
    "ALTER TABLE plannings ADD COLUMN unclear TEXT NOT NULL DEFAULT '[]'",    # what the orchestrator said was unclear
    "ALTER TABLE plannings ADD COLUMN seconds REAL NOT NULL DEFAULT 0",       # how long Claude was at work on it
    "ALTER TABLE plannings ADD COLUMN typed INTEGER NOT NULL DEFAULT 1",      # 0: some of the words are a button's, not his own
    """CREATE TABLE planning_steps (
        planning TEXT NOT NULL REFERENCES plannings (id),
        n        INTEGER NOT NULL,
        who      TEXT NOT NULL,  -- orchestrator or claude
        kind     TEXT NOT NULL,
        line     TEXT NOT NULL,  -- plain, for the panel
        full     TEXT NOT NULL,  -- all of it, one press away
        at       TEXT NOT NULL,
        PRIMARY KEY (planning, n)
    )""",
    """CREATE TABLE planning_files (
        planning TEXT NOT NULL REFERENCES plannings (id),
        kind     TEXT NOT NULL REFERENCES context_kinds (name),
        target   TEXT NOT NULL,  -- vault:path of a note, or a path in the project
        reason   TEXT NOT NULL,
        given    INTEGER NOT NULL,  -- 1: in the briefing; 0: Claude read it itself
        sha256   TEXT NOT NULL,  -- of what Claude has
        at       TEXT NOT NULL,
        PRIMARY KEY (planning, kind, target)
    )""",
    """CREATE TABLE planning_questions (
        id       TEXT PRIMARY KEY,
        planning TEXT NOT NULL REFERENCES plannings (id),
        text     TEXT NOT NULL,
        choice   INTEGER NOT NULL,  -- 1: Claude asked what to choose; 0: a plain fact
        answer   TEXT,              -- NULL: nothing settles it
        basis    TEXT,
        at       TEXT NOT NULL
    )""",
)
# v22 (commit 24.0), frozen: v21 plus what the orchestrator objected to.
V22_TABLES = (*V21_TABLES, "INSERT INTO item_kinds VALUES ('unanswered')",
    """CREATE TABLE planning_objections (
        planning TEXT NOT NULL REFERENCES plannings (id),
        id       TEXT NOT NULL,  -- o1, o2, ... in one conversation
        about    TEXT NOT NULL,
        quote    TEXT NOT NULL,  -- the plan's own words it's about
        evidence TEXT NOT NULL,
        detail   TEXT NOT NULL,
        plain    TEXT NOT NULL,
        status   TEXT NOT NULL,  -- dropped (it didn't hold), raised, answered, accepted, or his
        answer   TEXT,           -- Claude's, in plain words
        basis    TEXT,           -- what Claude's answer rests on
        at       TEXT NOT NULL,
        PRIMARY KEY (planning, id)
    )""",
)
SAMPLE_MESSAGE_ROWS_V13 = (
    "INSERT INTO items VALUES ('i1', 'alpha', 'decision', NULL, 't1', NULL, 'Which one?', '[]', 1, 'open', NULL, NULL, NULL, 'x', 'x')",
    "INSERT INTO briefs VALUES ('r1', 'Going well.', 'x')",
    "INSERT INTO messages VALUES ('m1', 'alpha', NULL, 'run', 't1', 1, '[[g]]', 'ask', 'tests', 'orchestrator', 'What?', '[]', "
    "'waiting', NULL, NULL, NULL, NULL, NULL, 'i1', NULL, 0.0, 0, 'x', 'x')",
)

DDL = {3: (V3_PROPOSALS, *CHANGESETS, INDEX), 4: (V4_PROPOSALS, *CHANGESETS, INDEX),
       5: (V4_PROPOSALS, *CHANGESETS, INDEX, *V5_PLAN_RUNS), 6: (V4_PROPOSALS, *CHANGESETS, INDEX, *V6_PLAN_RUNS),
       7: (V4_PROPOSALS, *CHANGESETS, INDEX, *V7_PLAN_RUNS), 8: V8_TABLES, 9: V9_TABLES, 10: V10_TABLES,
       11: V11_TABLES, 12: V12_TABLES, 13: V13_TABLES, 14: V14_TABLES, 15: V15_TABLES,
       16: V16_TABLES, 17: V17_TABLES, 18: V18_TABLES, 19: V19_TABLES, 20: V20_TABLES, 21: V21_TABLES, 22: V22_TABLES}
SAMPLE_ROWS = {5: SAMPLE_PLAN_ROWS, 6: SAMPLE_PLAN_ROWS_V6, 7: SAMPLE_PLAN_ROWS_V7, 8: SAMPLE_PLAN_ROWS_V7,
               9: (*SAMPLE_PLAN_ROWS_V7, *SAMPLE_CONTEXT_ROWS_V9),
               10: (*SAMPLE_PLAN_ROWS_V7, *SAMPLE_CONTEXT_ROWS_V10),
               11: (*SAMPLE_PLAN_ROWS_V7, *SAMPLE_CONTEXT_ROWS_V10, *SAMPLE_PICK_ROWS_V11)}
SAMPLE_ROWS[12] = SAMPLE_ROWS[11]
SAMPLE_ROWS[13] = (*SAMPLE_ROWS[12], *SAMPLE_MESSAGE_ROWS_V13)
SAMPLE_ROWS[14] = SAMPLE_ROWS[13]
SAMPLE_ROWS[15] = SAMPLE_ROWS[14]
SAMPLE_ROWS[18] = tuple(r.removesuffix(")") + ", NULL)" if r.startswith("INSERT INTO items ") else r for r in SAMPLE_ROWS[15])  # its title

COLUMNS = ("id", "vault", "rel_path", "kind", "content", "base_sha256", "base_content", "source", "summary",
           "created_at", "updated_at", "status", "status_reason", "commit_sha", "target_path", "repo_path",
           "base_head")
V3_STATUSES = ("pending", "applying", "applied", "rejected", "stale", "failed")


def sample_proposals(statuses=V3_STATUSES) -> list[dict[str, Any]]:
    """One row per status, every column filled with a distinct value (NULLs too, where a column allows one)."""
    rows = []
    for i, status in enumerate(statuses):
        rows.append({
            "id": f"0000000000{i:04d}", "vault": "alpha", "rel_path": f"inbox/n{i}.md",
            "kind": "edit" if i % 2 else "create", "content": f"content {i} ✓\n",
            "base_sha256": f"{i:064x}" if i % 2 else None, "base_content": f"old {i}\n" if i % 2 else None,
            "source": ("deepseek", "claude", "human")[i % 3], "summary": f"summary {i}",
            "created_at": f"2026-11-2{i}T00:00:00+00:00", "updated_at": f"2026-11-2{i}T01:00:00+00:00",
            "status": status, "status_reason": f"reason {i}" if status in ("rejected", "stale", "failed") else None,
            "commit_sha": f"{i:040x}" if status == "applied" else None,
            "target_path": f"/repo/vault/inbox/n{i}.md" if status in ("applying", "applied") else None,
            "repo_path": "/repo" if status in ("applying", "applied") else None,
            "base_head": f"{i + 100:040x}" if status in ("applying", "applied") else None,
        })
    return rows


def sample_changesets() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Two change sets: an applied three-path one (a create, an edit, a delete) and a failed one-path one."""
    sets = [
        {"id": "cs000000000001", "repo_path": "/repo", "base_head": "a" * 40, "summary": "answer q-x",
         "status": "applied", "status_reason": None, "commit_sha": "b" * 40,
         "created_at": "2026-11-26T00:00:00+00:00", "updated_at": "2026-11-26T00:00:01+00:00"},
        {"id": "cs000000000002", "repo_path": "/repo", "base_head": None, "summary": "add: paper.pdf",
         "status": "failed", "status_reason": "interrupted", "commit_sha": None,
         "created_at": "2026-11-26T02:00:00+00:00", "updated_at": "2026-11-26T02:00:01+00:00"},
    ]
    paths = [
        {"changeset_id": "cs000000000001", "seq": 0, "target_path": "/repo/vault/decisions/x.md", "prior": None,
         "prior_mode": None, "new": b"# x\n", "staged": 1},
        {"changeset_id": "cs000000000001", "seq": 1, "target_path": "/repo/vault/questions/q-x.md",
         "prior": b"answered: false\n\x00binary", "prior_mode": 0o100644, "new": b"answered: true\n", "staged": 0},
        {"changeset_id": "cs000000000001", "seq": 2, "target_path": "/repo/vault/inbox/x.md", "prior": b"# draft\n",
         "prior_mode": 0o100600, "new": None, "staged": 0},
        {"changeset_id": "cs000000000002", "seq": 0, "target_path": "/repo/vault/sources/paper.md", "prior": None,
         "prior_mode": None, "new": b"# paper\n", "staged": 1},
    ]
    return sets, paths


def _insert(con: sqlite3.Connection, table: str, rows: list[dict[str, Any]]) -> None:
    for r in rows:
        con.execute(f"INSERT INTO {table} ({', '.join(r)}) VALUES ({', '.join('?' * len(r))})", tuple(r.values()))


def build_queue(path: Path, version: int, *, proposals=None, changesets=None, extra_sql: tuple[str, ...] = ()) -> None:
    """A queue file at ``version`` holding the sample rows (or the ones given), in WAL mode like the real one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, isolation_level=None)
    try:
        con.execute("PRAGMA journal_mode = WAL")
        con.execute("BEGIN")
        for ddl in DDL[version]:
            con.execute(ddl)
        _insert(con, "proposals", sample_proposals() if proposals is None else proposals)
        sets, paths = sample_changesets() if changesets is None else changesets
        _insert(con, "changesets", sets)
        _insert(con, "changeset_paths", paths)
        for sql in (*SAMPLE_ROWS.get(version, ()), *extra_sql):
            con.execute(sql)
        con.execute(f"PRAGMA user_version = {version}")
        con.execute("COMMIT")
    finally:
        con.close()


def dump(path: Path) -> dict[str, Any]:
    """Every row of every queue table, by primary key, plus the schema version."""
    con = sqlite3.connect(path)
    try:
        out: dict[str, Any] = {"user_version": con.execute("PRAGMA user_version").fetchone()[0]}
        out["proposals"] = [dict(zip(COLUMNS, r)) for r in
                            con.execute(f"SELECT {', '.join(COLUMNS)} FROM proposals ORDER BY id")]
        out["changesets"] = [r for r in con.execute("SELECT * FROM changesets ORDER BY id")]
        out["changeset_paths"] = [r for r in con.execute("SELECT * FROM changeset_paths ORDER BY changeset_id, seq")]
        return out
    finally:
        con.close()


def all_table_sql(path: Path) -> dict[str, str]:
    """{name: sql} for every table and index in the file."""
    con = sqlite3.connect(path)
    try:
        return dict(con.execute("SELECT name, sql FROM sqlite_master WHERE sql IS NOT NULL ORDER BY name"))
    finally:
        con.close()


def table_sql(path: Path, name: str) -> str | None:
    con = sqlite3.connect(path)
    try:
        row = con.execute("SELECT sql FROM sqlite_master WHERE name = ?", (name,)).fetchone()
        return row[0] if row else None
    finally:
        con.close()
