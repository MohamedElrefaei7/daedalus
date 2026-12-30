"""The proposal queue: SQLite at ~/.local/state/daedalus/queue.sqlite.

The queue lives outside every vault. The terminal and daedalus-mcp are
separate processes that write it at the same time, so it runs in WAL mode
with a busy timeout, and every operation is one short transaction on its
own connection.

Crash recovery: apply() marks a proposal "applying" (recording the target,
its repo, and HEAD) before it replaces the file. Every time the queue opens,
applying records whose apply is no longer running are reconciled: if a commit
carrying the proposal's Daedalus-Change trailer exists, the proposal is
applied; otherwise the old content is restored (or a create removed), the
path unstaged, and the proposal marked failed with reason "interrupted".

Change sets: a write of several paths as one commit (/answer, /promote, and
plan approval later). apply.apply_changes records one "applying" change set
with every path's prior and new content before it writes anything, so
reconciliation can restore all of them, or mark it applied if the commit
carrying its Daedalus-Change trailer landed.

Superseded (schema v4, commit 11): revising a plan marks its previous version
"superseded" if that version is still pending, in the same transaction that
inserts the revision. Nothing is ever deleted; every version stays readable.
"""

from __future__ import annotations

import os
import secrets
import sqlite3
import threading
import time
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable

from daedalus import places

from . import vaultio
from .errors import (  # re-exported: callers import these from daedalus.core.queue
    CommitFailed, DraftInvalid, LockBusy, NotPending, PlanApprovalOnly, ProposalError, ProposalTooLarge,
    StaleProposal, UnknownProposal,
)

STATE_ROOT = places.at(".local/state/daedalus")
MAX_CONTENT_BYTES = 256 * 1024
SCHEMA_VERSION = 28

KINDS = ("create", "edit")
STATUSES = ("pending", "applying", "applied", "rejected", "stale", "failed", "superseded")
CHANGESET_STATUSES = ("applying", "applied", "failed")
# Plan runs (v5, commit 12): run state lives here, never in the vault; the plan note isn't edited after approval.
RUN_STATUSES = ("pending", "running", "done", "stopped", "failed")
# A task can also end satisfied_at_base (v7, commit 12c): its goal already held, verified and accepted.
TASK_STATUSES = RUN_STATUSES + ("satisfied_at_base",)
FINISHED_TASK = ("done", "satisfied_at_base")
STOP_REASONS = ("question", "checkin", "daily_cap", "interrupted", "preflight", "max_iterations", "budget",
                "honest_done_refused", "integration",  # v12 (commit 18c): its work conflicts with the plan branch
                "setup")  # v18 (commit 22e): the project isn't ready, which is never the plan's fault
RESUMABLE = ("question", "checkin", "daily_cap", "interrupted", "setup")
# A run (not a task) can also fail its final full-suite gate (v6, commit 12b); not resumable.
# One that ends because a task failed "needs revision" (v12, commit 18c): its stop text names what failed.
RUN_STOP_REASONS = STOP_REASONS + ("final_suite", "needs_revision")
# Context sets (v9, commit 13): what an entry or a logged read is, which tool read it, and what opened a window.
CONTEXT_KINDS = ("note", "code")
CONTEXT_READ_TOOLS = ("read_note", "read_code", "read_context")
CONTEXT_WINDOW_OPENERS = ("server_start", "read_context")
# v11 (commit 16b): the picker. A pick is DeepSeek's proposed change to the set; it applies at once,
# or waits for Apply anyway when it would pass the soft cap, and Undo restores the set from before it exactly.
PICK_STATUSES = ("proposed", "over_cap", "applied", "undone")
# v13 (commit 19): what agents say to each other (core.messages).
MESSAGE_KINDS = ("ask", "tell")
MESSAGE_STATUSES = ("open", "passed", "waiting", "answered", "closed", "sent")
BASIS_KINDS = ("plan", "decision", "practice", "fact", "idea")
ITEM_KINDS = ("decision", "practice", "merge", "checkin", "lint", "cap", "failed", "planning", "planned", "unanswered", "script")  # what waits for Mohamed (core.items)
ITEM_STATUSES = ("open", "done", "gone")
# v20 (commit 23d): what Mohamed asked Claude to plan, or to change in a plan (core.planning).
# v21 (commit 23e): planning is Claude at work on it now, paused is where it stopped, with the reason beside it.
PLANNING_STATUSES = ("waiting", "done", "dropped", "planning", "paused")
# v24 (commit 25.0): what was done to the project itself (core.versions).
VERSION_STATUSES = ("moving", "done", "failed", "undone")
ASK_STATUSES = ("open", "done", "stale", "dropped")


def reference_values() -> dict[str, tuple[str, ...]]:
    """★ Every status and stop reason is a row in a small reference table, and each column holding one is a
    foreign key to it (v8; PRAGMA foreign_keys is on for every connection). Adding a status is adding it to its
    tuple here and bumping SCHEMA_VERSION: the migration INSERTs the row, and no table is rebuilt."""
    return {
        "proposal_statuses": STATUSES,
        "changeset_statuses": CHANGESET_STATUSES,
        "run_statuses": RUN_STATUSES,
        "task_statuses": TASK_STATUSES,
        "task_stop_reasons": STOP_REASONS,
        "run_stop_reasons": RUN_STOP_REASONS,
        "context_kinds": CONTEXT_KINDS,
        "context_read_tools": CONTEXT_READ_TOOLS,
        "context_window_openers": CONTEXT_WINDOW_OPENERS,
        "context_pick_statuses": PICK_STATUSES,
        "message_kinds": MESSAGE_KINDS,
        "message_statuses": MESSAGE_STATUSES,
        "basis_kinds": BASIS_KINDS,
        "item_kinds": ITEM_KINDS,
        "item_statuses": ITEM_STATUSES,
        "planning_statuses": PLANNING_STATUSES,
        "version_statuses": VERSION_STATUSES,
        "ask_statuses": ASK_STATUSES,
    }


_TABLE = """
CREATE TABLE {name} (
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
    status        TEXT NOT NULL REFERENCES proposal_statuses (name),
    status_reason TEXT,
    commit_sha    TEXT,
    target_path   TEXT,  -- set when applying: the authorized real path
    repo_path     TEXT,  -- set when applying: the repo it commits into
    base_head     TEXT   -- set when applying: HEAD before the write
)
"""
_CHANGESETS_TABLE = """CREATE TABLE {name} (
        id            TEXT PRIMARY KEY,
        repo_path     TEXT NOT NULL,
        base_head     TEXT,
        summary       TEXT NOT NULL,
        status        TEXT NOT NULL REFERENCES changeset_statuses (name),
        status_reason TEXT,
        commit_sha    TEXT,
        created_at    TEXT NOT NULL,
        updated_at    TEXT NOT NULL
    )"""
_CHANGESET_PATHS_TABLE = """CREATE TABLE changeset_paths (
        changeset_id  TEXT NOT NULL REFERENCES changesets (id),
        seq           INTEGER NOT NULL,
        target_path   TEXT NOT NULL,  -- the authorized real path
        prior         BLOB,           -- NULL: the path didn't exist
        prior_mode    INTEGER,
        new           BLOB,           -- NULL: the change deletes the path
        staged        INTEGER NOT NULL,  -- 1 if apply git-added it (a new or untracked path)
        PRIMARY KEY (changeset_id, seq)
    )"""
_CHANGESET_COLUMNS = ("id", "repo_path", "base_head", "summary", "status", "status_reason", "commit_sha",
                      "created_at", "updated_at")
_PLAN_RUNS_TABLE = """CREATE TABLE {name} (
        id             TEXT PRIMARY KEY,
        plan_change_id TEXT NOT NULL,
        project        TEXT NOT NULL,
        slug           TEXT NOT NULL,
        version        INTEGER NOT NULL,
        branch         TEXT NOT NULL,
        worktree_path  TEXT NOT NULL,
        wt_slug        TEXT NOT NULL,
        status         TEXT NOT NULL REFERENCES run_statuses (name),
        stop_reason    TEXT REFERENCES run_stop_reasons (name),
        stop_text      TEXT,
        started_at     TEXT NOT NULL,
        ended_at       TEXT,
        updated_at     TEXT NOT NULL,
        final_output   TEXT,   -- v6: the full suite's output when the final gate failed
        merged_sha     TEXT    -- v7: the merge that took the branch into your checkout; set means closed
    )"""
_PLAN_RUNS_V5_COLUMNS = ("id", "plan_change_id", "project", "slug", "version", "branch", "worktree_path", "wt_slug",
                         "status", "stop_reason", "stop_text", "started_at", "ended_at", "updated_at")
_PLAN_TASKS_TABLE = """CREATE TABLE {name} (
        plan_run_id   TEXT NOT NULL REFERENCES plan_runs (id),
        task_id       TEXT NOT NULL,
        idx           INTEGER NOT NULL,
        summary       TEXT NOT NULL,
        status        TEXT NOT NULL REFERENCES task_statuses (name),
        stop_reason   TEXT REFERENCES task_stop_reasons (name),
        run_id        TEXT,           -- the coding loop's run id: its ledger rows and its logs
        base          TEXT,           -- the branch's commit when the task started
        baseline      TEXT,           -- JSON, measured once before the first iteration and never again
        iterations    INTEGER NOT NULL DEFAULT 0,  -- ★ over every batch, updated after every iteration
        cost_usd      REAL NOT NULL DEFAULT 0,     -- ★ over every batch (the ledger's rows for run_id)
        text          TEXT,           -- the question, check-in, stop message, or satisfied evidence
        started_at    TEXT,
        ended_at      TEXT,
        batches       TEXT,           -- v7: JSON, one entry per /run of the task: start, iterations, cost, stop
        satisfied_sha TEXT,           -- v7: the start commit a satisfied_at_base goal already held at
        PRIMARY KEY (plan_run_id, task_id)
    )"""
_PLAN_RUNS_V6_COLUMNS = _PLAN_RUNS_V5_COLUMNS + ("final_output",)
_PLAN_RUNS_V7_COLUMNS = _PLAN_RUNS_V6_COLUMNS + ("merged_sha",)
_PLAN_TASKS_V5_COLUMNS = ("plan_run_id", "task_id", "idx", "summary", "status", "stop_reason", "run_id", "base",
                          "baseline", "iterations", "cost_usd", "text", "started_at", "ended_at")
_PLAN_TASKS_V7_COLUMNS = _PLAN_TASKS_V5_COLUMNS + ("batches", "satisfied_sha")
# v9 (commit 13): context sets are state, not knowledge, so they live here and never in a vault. Only added.
_CONTEXT_TABLES = (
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
# v10 (commit 13 follow-ups): a refused read is logged too, with why, and never with a size: nothing was read. Two
# columns added (no rebuild); the CHECKs hold the rule in the file as well as in the code.
_CONTEXT_REFUSALS = (
    "ALTER TABLE context_reads ADD COLUMN refused INTEGER NOT NULL DEFAULT 0 "
    "CHECK (refused IN (0, 1) AND (refused = 0 OR chars = 0))",
    "ALTER TABLE context_reads ADD COLUMN refusal TEXT CHECK ((refused = 1) = (refusal IS NOT NULL))",
)
# v11 (commit 16b): why each entry is in the set (the picker's reason, shown on hover), and the picker's history.
_PICK_TABLES = (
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
# v14 (commit 21): Mohamed's Mark as checked, on a note agents wrote. It holds up to the last write he had seen.
_CHECK_TABLES = (
    """CREATE TABLE note_checks (
        project    TEXT NOT NULL,
        rel_path   TEXT NOT NULL,
        upto       TEXT NOT NULL REFERENCES note_writes (change_id),
        sha256     TEXT NOT NULL,
        checked_at TEXT NOT NULL
    )""",
    "CREATE INDEX note_checks_by_note ON note_checks (project, rel_path)",
)
# v17 (commit 22b): what a decision will be called, in the orchestrator's words.
_ITEM_TITLES = ("ALTER TABLE items ADD COLUMN title TEXT",)
# v20 (commit 23d): a decision in plain words, how often a writer was told its words can't be shown, and what he asked Claude for.
_PLAIN_TABLES = (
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
# v21 (commit 23e): a plan the orchestrator and Claude write together.
_CONVERSATION_TABLES = (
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
# v22 (commit 24.0): what the orchestrator objected to in Claude's plan, and what came of it.
_OBJECTION_TABLES = (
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
# v23 (commit 24a): what he pressed "Got it" on. It only says what the list leaves out: every record stays where it is.
_CLEARED_TABLES = (
    """CREATE TABLE cleared (
        project TEXT NOT NULL,  -- 'shared' for a lesson or practice: every project's list has those
        what    TEXT NOT NULL,  -- answer (a message's id) or kept (a shared note)
        ref     TEXT NOT NULL,
        at      TEXT NOT NULL,
        PRIMARY KEY (project, what, ref)
    )""",
)
# v24 (commit 25.0): adding, taking out, going back, and the rest. Nothing here is a copy of what git knows.
_VERSION_TABLES = (
    """CREATE TABLE version_actions (
        id         TEXT PRIMARY KEY,
        project    TEXT NOT NULL,
        kind       TEXT NOT NULL,
        keys       TEXT NOT NULL,  -- JSON: what it was about
        titles     TEXT NOT NULL,  -- JSON: what each was called then
        who        TEXT NOT NULL,  -- asked: Mohamed pressed it or said it; standing: his setting did it
        status     TEXT NOT NULL REFERENCES version_statuses (name),
        before     TEXT,           -- where main was
        target     TEXT,           -- ★ written before main moves, so a killed one can be told apart from a finished one
        detail     TEXT NOT NULL,  -- JSON
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )""",
    "CREATE INDEX version_actions_by_project ON version_actions (project, id)",
    """CREATE TABLE version_asks (    -- what he's asked before it happens, tied to what he was shown
        id         TEXT PRIMARY KEY,
        project    TEXT NOT NULL,
        kind       TEXT NOT NULL,
        args       TEXT NOT NULL,
        seen       TEXT NOT NULL,
        text       TEXT NOT NULL,
        status     TEXT NOT NULL REFERENCES ask_statuses (name),
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )""",
    """CREATE TABLE version_aside (project TEXT NOT NULL, key TEXT NOT NULL, at TEXT NOT NULL, PRIMARY KEY (project, key))""",
    """CREATE TABLE version_copies (project TEXT NOT NULL, slug TEXT NOT NULL, title TEXT NOT NULL, at TEXT NOT NULL, PRIMARY KEY (project, slug))""",
    """CREATE TABLE version_refused (  -- finished work that wasn't added by itself, and why
        project TEXT NOT NULL,
        key     TEXT NOT NULL,
        seen    TEXT NOT NULL,
        why     TEXT NOT NULL,  -- JSON
        at      TEXT NOT NULL,
        PRIMARY KEY (project, key)
    )""",
    """CREATE TABLE version_settings (project TEXT NOT NULL, name TEXT NOT NULL, value TEXT NOT NULL, at TEXT NOT NULL, PRIMARY KEY (project, name))""",
)
# v26 (commit 25c): a plan that went on another way, and what he and the orchestrator said about a decision that's still open.
_COMPARE_TABLES = (
    """CREATE TABLE reworks (
        id         TEXT PRIMARY KEY,
        project    TEXT NOT NULL,
        slug       TEXT NOT NULL,
        was        INTEGER NOT NULL,  -- the version that got stuck
        now        INTEGER NOT NULL,  -- the one that goes on
        from_run   TEXT NOT NULL REFERENCES plan_runs (id),
        task       TEXT NOT NULL,
        pieces     INTEGER NOT NULL,  -- 1: only more tries
        who        TEXT NOT NULL,     -- standing: his setting let it through; asked: he chose it
        created_at TEXT NOT NULL
    )""",
    """CREATE TABLE item_talk (
        id   TEXT PRIMARY KEY,
        item TEXT NOT NULL REFERENCES items (id),
        who  TEXT NOT NULL,  -- him or it
        text TEXT NOT NULL,
        his  TEXT,           -- his own words that it asks him to confirm as his answer
        at   TEXT NOT NULL
    )""",
    "CREATE INDEX item_talk_by_item ON item_talk (item, id)",
)
# v25 (commit 25a): the conversation on the Versions page.
_SAID_TABLES = (
    """CREATE TABLE version_says (
        id        TEXT PRIMARY KEY,
        project   TEXT NOT NULL,
        who       TEXT NOT NULL,  -- him, it, asked (what it asked the orchestrator) or answered (what came back)
        text      TEXT NOT NULL,
        action    TEXT,           -- the version_actions row it's about
        ask       TEXT,           -- the version_asks row it puts to him
        detail    TEXT NOT NULL,  -- JSON: what it's about, facts from the records, a link
        at        TEXT NOT NULL
    )""",
    "CREATE INDEX version_says_by_project ON version_says (project, id)",
)
# v28 (commit 26c): what his idea leaves open, what an agent put in for the time being, and which of its lines he decided otherwise since.
_IDEA_TABLES = (
    """CREATE TABLE idea_points (
        id         TEXT PRIMARY KEY,
        project    TEXT NOT NULL,
        kind       TEXT NOT NULL,  -- open: the idea leaves it open; placeholder: an agent put something in for now; later: he decided otherwise since
        said       TEXT NOT NULL,  -- the question, what it's a placeholder for, or what he decided
        line       TEXT NOT NULL,  -- the idea's own words, to the letter; '' for a placeholder
        status     TEXT NOT NULL,  -- open, settled, or gone
        decision   TEXT,           -- the note that settles it, a wikilink
        plan_run   TEXT,
        task       TEXT,
        place      TEXT,           -- a placeholder: the file it's in
        stands     TEXT,           -- and what's written there for now
        created_at TEXT NOT NULL,
        settled_at TEXT
    )""",
    "CREATE INDEX idea_points_by_project ON idea_points (project, status)",
    """CREATE TABLE idea_looks (
        project TEXT PRIMARY KEY,
        idea    TEXT NOT NULL,  -- the sha256 of the text that was looked at
        decided TEXT NOT NULL,  -- and of the decisions it was held against
        status  TEXT NOT NULL,  -- looking, done or failed
        why     TEXT NOT NULL,
        at      TEXT NOT NULL
    )""",
)
# v19 (commit 23.0): what lint said of a plan's finished code.
_LINT_TABLES = (
    """CREATE TABLE plan_lints (
        plan_run TEXT PRIMARY KEY REFERENCES plan_runs (id),
        found    INTEGER NOT NULL,  -- errors the plan had added, before they went back to their agents
        left     TEXT NOT NULL,     -- JSON: the ones still there
        problem  TEXT,              -- why it couldn't be checked
        at       TEXT NOT NULL
    )""",
)
# v13 (commit 19): messages between agents.
_MESSAGE_TABLES = (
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
_INDEXES = ("CREATE INDEX IF NOT EXISTS proposals_by_status ON proposals (status, vault, id)",
            "CREATE INDEX IF NOT EXISTS plan_runs_by_plan ON plan_runs (project, plan_change_id)")

_V1_COLUMNS = (
    "id", "vault", "rel_path", "kind", "content", "base_sha256", "base_content", "source", "summary",
    "created_at", "updated_at", "status", "status_reason", "commit_sha",
)
_COLUMNS = _V1_COLUMNS + ("target_path", "repo_path", "base_head")

# Lowercase Crockford base32, which sorts in the same order as the numbers it encodes.
_ALPHABET = "0123456789abcdefghjkmnpqrstvwxyz"

_reconciling = False


@dataclass(frozen=True)
class Proposal:
    id: str
    vault: str
    rel_path: str
    kind: str
    content: str
    base_sha256: str | None
    base_content: str | None
    source: str
    summary: str
    created_at: str
    updated_at: str
    status: str
    status_reason: str | None
    commit_sha: str | None
    target_path: str | None = None
    repo_path: str | None = None
    base_head: str | None = None


def queue_path() -> Path:
    return STATE_ROOT / "queue.sqlite"


def connect() -> sqlite3.Connection:
    path = queue_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, timeout=30, isolation_level=None)  # autocommit: one statement, one transaction
    con.execute("PRAGMA busy_timeout = 30000")
    _ensure_wal(con)
    con.execute("PRAGMA synchronous = NORMAL")
    _ensure_schema(con)
    con.execute("PRAGMA foreign_keys = ON")  # ★ every connection: a status no reference table holds is refused
    if not _reconciling and not vaultio.lock_held_here():
        if con.execute("SELECT 1 FROM proposals WHERE status = 'applying' UNION ALL "
                       "SELECT 1 FROM changesets WHERE status = 'applying' LIMIT 1").fetchone():
            reconcile()
    if con.execute("SELECT 1 FROM plan_runs WHERE status = 'running' LIMIT 1").fetchone():
        reconcile_plan_runs(con)
    return con


# Plan runs: a 'running' run whose process is gone is interrupted ---------------------------

INTERRUPTED_RUN = "the process running it stopped (killed, crashed, or closed); it's resumable"


def plan_run_lock_path(run_id: str) -> Path:
    return STATE_ROOT / "plan-runs" / f"{run_id}.lock"


def plan_run_live(run_id: str) -> bool:
    """A running plan run holds an OS lock on its lock file for as long as its process lives (like the write
    lock: the kernel drops it when the process exits or crashes). Free means no process is running it."""
    import fcntl

    path = plan_run_lock_path(run_id)
    if not path.exists():
        return False
    fd = os.open(path, os.O_RDWR)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    else:
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    finally:
        os.close(fd)


def reconcile_plan_runs(con: sqlite3.Connection) -> list[str]:
    """Mark every 'running' plan run (and its running task) stopped / interrupted if no process runs it."""
    settled = []
    for (run_id,) in con.execute("SELECT id FROM plan_runs WHERE status = 'running'").fetchall():
        if plan_run_live(run_id):
            continue
        now, text = _now(), INTERRUPTED_RUN
        con.execute("BEGIN IMMEDIATE")
        try:
            con.execute("UPDATE plan_tasks SET status = 'stopped', stop_reason = 'interrupted', text = ?, "
                        "ended_at = ? WHERE plan_run_id = ? AND status = 'running'", (text, now, run_id))
            con.execute("UPDATE plan_runs SET status = 'stopped', stop_reason = 'interrupted', stop_text = ?, "
                        "ended_at = ?, updated_at = ? WHERE id = ? AND status = 'running'", (text, now, now, run_id))
            con.execute("COMMIT")
        except BaseException:
            con.execute("ROLLBACK")
            raise
        settled.append(run_id)
    return settled


def _table_exists(con: sqlite3.Connection, name: str) -> bool:
    return con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)).fetchone() is not None


def _rebuild(con: sqlite3.Connection, table: str, ddl: str, cols: tuple[str, ...]) -> None:
    """Copy ``table`` into its current definition, rows kept, then swap it in."""
    names = ", ".join(cols)
    con.execute(f"DROP TABLE IF EXISTS {table}_new")
    con.execute(ddl.format(name=f"{table}_new"))
    con.execute(f"INSERT INTO {table}_new ({names}) SELECT {names} FROM {table}")
    con.execute(f"DROP TABLE {table}")
    con.execute(f"ALTER TABLE {table}_new RENAME TO {table}")


def _sync_reference_rows(con: sqlite3.Connection) -> None:
    for table, values in reference_values().items():
        con.execute(f"CREATE TABLE IF NOT EXISTS {table} (name TEXT PRIMARY KEY) WITHOUT ROWID")
        con.executemany(f"INSERT OR IGNORE INTO {table} (name) VALUES (?)", [(v,) for v in values])


def _to_v8(con: sqlite3.Connection, version: int) -> None:
    """★ The last rebuild (commit 12c follow-ups): every status and stop-reason CHECK becomes a foreign key to a
    reference table. Earlier, v1 and v3 rebuilt proposals and v5 and v6 the plan-run tables, each only because a
    CHECK can't be altered in SQLite. One rebuild here covers every older version, rows kept."""
    if _table_exists(con, "proposals"):
        _rebuild(con, "proposals", _TABLE, _V1_COLUMNS if version < 2 else _COLUMNS)
    else:
        con.execute(_TABLE.format(name="proposals"))
    if _table_exists(con, "changesets"):  # v3 on
        _rebuild(con, "changesets", _CHANGESETS_TABLE, _CHANGESET_COLUMNS)
    else:
        con.execute(_CHANGESETS_TABLE.format(name="changesets"))
        con.execute(_CHANGESET_PATHS_TABLE)
    if _table_exists(con, "plan_runs"):  # v5 on
        run_cols = {5: _PLAN_RUNS_V5_COLUMNS, 6: _PLAN_RUNS_V6_COLUMNS}.get(version, _PLAN_RUNS_V7_COLUMNS)
        task_cols = _PLAN_TASKS_V7_COLUMNS if version >= 7 else _PLAN_TASKS_V5_COLUMNS
        _rebuild(con, "plan_runs", _PLAN_RUNS_TABLE, run_cols)
        _rebuild(con, "plan_tasks", _PLAN_TASKS_TABLE, task_cols)
    else:
        con.execute(_PLAN_RUNS_TABLE.format(name="plan_runs"))
        con.execute(_PLAN_TASKS_TABLE.format(name="plan_tasks"))


def _ensure_schema(con: sqlite3.Connection) -> None:
    """Create the tables, or migrate in place. Below v8, one rebuild into the current definitions (``_to_v8``);
    from v8 on, a migration only adds: reference rows (a new status), tables, columns. Every migration ends with
    ``foreign_key_check``, so no row it keeps names a status or a parent that isn't there."""
    if con.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION:
        return
    con.execute("PRAGMA foreign_keys = OFF")  # a rebuild drops and renames tables; checked in full before COMMIT
    con.execute("BEGIN IMMEDIATE")
    try:
        version = con.execute("PRAGMA user_version").fetchone()[0]  # re-check under the lock
        _sync_reference_rows(con)  # every migration: a status added to a tuple is an INSERT, nothing more
        if version < 8:
            _to_v8(con, version)
        if version < 9:  # tables added, nothing rebuilt
            for ddl in _CONTEXT_TABLES:
                con.execute(ddl)
        if version < 10:  # columns added, nothing rebuilt
            for ddl in _CONTEXT_REFUSALS:
                con.execute(ddl)
        if version < 11:  # tables added, nothing rebuilt
            for ddl in _PICK_TABLES:
                con.execute(ddl)
        if version < 13:  # tables added, nothing rebuilt
            for ddl in _MESSAGE_TABLES:
                con.execute(ddl)
        if version < 14:  # a table added, nothing rebuilt
            for ddl in _CHECK_TABLES:
                con.execute(ddl)
        if version < 17:  # a column added, nothing rebuilt
            for ddl in _ITEM_TITLES:
                con.execute(ddl)
        if version < 19:  # a table added, nothing rebuilt
            for ddl in _LINT_TABLES:
                con.execute(ddl)
        if version < 20:  # columns and tables added, nothing rebuilt
            for ddl in _PLAIN_TABLES:
                con.execute(ddl)
        if version < 21:  # columns and tables added, nothing rebuilt
            for ddl in _CONVERSATION_TABLES:
                con.execute(ddl)
        if version < 22:  # a table added, nothing rebuilt
            for ddl in _OBJECTION_TABLES:
                con.execute(ddl)
        if version < 23:  # a table added, nothing rebuilt
            for ddl in _CLEARED_TABLES:
                con.execute(ddl)
        if version < 24:  # tables added, nothing rebuilt
            for ddl in _VERSION_TABLES:
                con.execute(ddl)
            # ★ Work that was finished before this was here waits for his word: it's never added by itself.
            con.execute("INSERT INTO version_settings VALUES ('*', 'since', ?, ?)", (_now(), _now()))
        if version < 25:  # a table added, nothing rebuilt
            for ddl in _SAID_TABLES:
                con.execute(ddl)
        if version < 26:  # tables added, nothing rebuilt
            for ddl in _COMPARE_TABLES:
                con.execute(ddl)
        if version < 28:  # tables added, nothing rebuilt
            for ddl in _IDEA_TABLES:
                con.execute(ddl)
        for ddl in _INDEXES:
            con.execute(ddl)
        bad = con.execute("PRAGMA foreign_key_check").fetchall()
        if bad:
            raise sqlite3.IntegrityError(f"the queue migration would leave rows that break a foreign key: {bad[:5]}")
        if version < SCHEMA_VERSION:
            con.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise


def _ensure_wal(con: sqlite3.Connection, timeout: float = 30.0) -> None:
    """Switch to WAL once; WAL persists in the file, so later connections only read the mode.

    SQLite reports the switch as busy *without* calling the busy handler when
    another process holds the new database open, so the switch is retried here.
    """
    deadline = time.monotonic() + timeout
    delay = 0.005
    while con.execute("PRAGMA journal_mode").fetchone()[0].lower() != "wal":
        try:
            con.execute("PRAGMA journal_mode = WAL")
        except sqlite3.OperationalError as e:
            if "locked" not in str(e) and "busy" not in str(e):
                raise
            if time.monotonic() > deadline:
                raise
            time.sleep(delay)
            delay = min(delay * 2, 0.2)


def _encode(n: int, width: int) -> str:
    out = []
    for _ in range(width):
        n, r = divmod(n, 32)
        out.append(_ALPHABET[r])
    return "".join(reversed(out))


_newest = (0, 0)  # the last id this process gave: its millisecond, and the rest
_ids = threading.Lock()


def new_id() -> str:
    """14 characters: 9 encode the millisecond (sortable by time), 5 are random. ★ Ids a process makes always sort in the order it
    made them, two in one millisecond too: lists are put in order by id, and "since the last one he checked" is a comparison."""
    global _newest
    with _ids:
        ms, rest = time.time_ns() // 1_000_000, secrets.randbits(25)
        if (ms, rest) <= _newest or ms == _newest[0]:
            ms, rest = _newest[0], _newest[1] + 1 + secrets.randbits(12)
            if rest >> 25:
                ms, rest = ms + 1, secrets.randbits(24)
        _newest = (ms, rest)
    return _encode(ms, 9) + _encode(rest, 5)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _row(row: tuple) -> Proposal:
    return Proposal(**dict(zip(_COLUMNS, row)))


def insert(
    *, vault: str, rel_path: str, kind: str, content: str, source: str, summary: str,
    base_sha256: str | None = None, base_content: str | None = None, supersede: str | None = None,
    on_insert: Callable[[sqlite3.Connection, str], Any] | None = None,
) -> Proposal:
    """Insert a pending proposal. With ``supersede``, that proposal is marked superseded in the same
    transaction if it's still pending (a plan revision); any other status is left as it is. ``on_insert(con, id)`` adds
    what belongs to it, in that transaction too."""
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {KINDS}")
    size = len(content.encode("utf-8"))
    if size > MAX_CONTENT_BYTES:
        raise ProposalTooLarge(f"content is {size} bytes; the cap is {MAX_CONTENT_BYTES}")
    now = _now()
    with closing(connect()) as con:
        for _ in range(10):  # an id collision needs the same millisecond and 25 random bits
            pid = new_id()
            con.execute("BEGIN IMMEDIATE")
            try:
                con.execute(
                    f"INSERT INTO proposals ({', '.join(_V1_COLUMNS)}) VALUES ({', '.join('?' * len(_V1_COLUMNS))})",
                    (pid, vault, rel_path, kind, content, base_sha256, base_content, source, summary,
                     now, now, "pending", None, None),
                )
                if supersede is not None:
                    con.execute("UPDATE proposals SET status = 'superseded', status_reason = ?, updated_at = ? "
                                "WHERE id = ? AND status = 'pending'", (f"superseded by {pid}", now, supersede))
                if on_insert is not None:
                    on_insert(con, pid)
                con.execute("COMMIT")
            except sqlite3.IntegrityError:
                con.execute("ROLLBACK")
                continue
            except BaseException:
                con.execute("ROLLBACK")
                raise
            return get(pid, con)
    raise ProposalError("could not allocate a unique proposal id")


def find(change_id: str) -> Proposal | None:
    try:
        return get(change_id)
    except UnknownProposal:
        return None


def get(change_id: str, con: sqlite3.Connection | None = None) -> Proposal:
    if con is None:
        with closing(connect()) as own:
            return get(change_id, own)
    row = con.execute(f"SELECT {', '.join(_COLUMNS)} FROM proposals WHERE id = ?", (change_id,)).fetchone()
    if row is None:
        raise UnknownProposal(f"no proposal {change_id!r}")
    return _row(row)


def transition(
    change_id: str, from_status: str, to_status: str, *, reason: str | None = None, commit_sha: str | None = None,
    **applying: str | None,
) -> bool:
    """Compare-and-set the status; False if the record wasn't in ``from_status``.

    ``applying`` may set target_path, repo_path, base_head.
    """
    if to_status not in STATUSES:
        raise ValueError(f"status must be one of {STATUSES}")
    unknown = set(applying) - {"target_path", "repo_path", "base_head"}
    if unknown:
        raise ValueError(f"unknown columns {sorted(unknown)}")
    sets = ["status = ?", "status_reason = ?", "commit_sha = COALESCE(?, commit_sha)", "updated_at = ?"]
    args: list[object] = [to_status, reason, commit_sha, _now()]
    for col, value in applying.items():
        sets.append(f"{col} = ?")
        args.append(value)
    with closing(connect()) as con:
        cur = con.execute(
            f"UPDATE proposals SET {', '.join(sets)} WHERE id = ? AND status = ?", (*args, change_id, from_status)
        )
        return cur.rowcount == 1


def select(status: str | None = None, vault: str | None = None, newest_first: bool = False,
           limit: int | None = None) -> list[Proposal]:
    where, args = [], []
    if status is not None:
        where.append("status = ?")
        args.append(status)
    if vault is not None:
        where.append("vault = ?")
        args.append(vault)
    sql = f"SELECT {', '.join(_COLUMNS)} FROM proposals"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY updated_at DESC, id DESC" if newest_first else " ORDER BY id"
    if limit is not None:
        sql += " LIMIT ?"
        args.append(limit)
    with closing(connect()) as con:
        return [_row(r) for r in con.execute(sql, args)]


def statuses(ids: Iterable[str] | None = None) -> dict[str, str]:
    """{id: status} for every record (or just ``ids``); used by integrity checks."""
    with closing(connect()) as con:
        rows = con.execute("SELECT id, status FROM proposals").fetchall()
    wanted = set(ids) if ids is not None else None
    return {pid: st for pid, st in rows if wanted is None or pid in wanted}


# Crash recovery -------------------------------------------------------------------------

INTERRUPTED = "interrupted"


def reconcile() -> list[str]:
    """Settle every 'applying' record whose apply is no longer running; returns their ids.

    Taking the write lock without waiting is the test for "no longer running":
    a live apply holds it for its whole duration. If it's held, try again next open.
    """
    global _reconciling
    if _reconciling or vaultio.lock_held_here():
        return []
    try:
        lock = vaultio.write_lock(timeout=0)
        lock.__enter__()
    except LockBusy:
        return []
    _reconciling = True
    try:
        settled = []
        _drop_unwritten()
        for rec in select(status="applying"):
            try:
                _reconcile_one(rec)
                settled.append(rec.id)
            except Exception:
                continue  # leave it applying; the next open retries
        for cs in changesets(status="applying"):
            try:
                _reconcile_changeset(cs)
                settled.append(cs.id)
            except Exception:
                continue
        return settled
    finally:
        _reconciling = False
        lock.__exit__(None, None, None)


def _drop_unwritten() -> None:
    """★ An agent's own write that died before it began (commit 19c) never becomes a proposal waiting for Mohamed."""
    with closing(connect()) as con:
        con.execute("UPDATE proposals SET status = 'failed', status_reason = ?, updated_at = ? WHERE status = 'pending' "
                    "AND id IN (SELECT change_id FROM note_writes)", (INTERRUPTED, _now()))


def _reconcile_one(rec: Proposal) -> None:
    repo = Path(rec.repo_path) if rec.repo_path else None
    target = Path(rec.target_path) if rec.target_path else None
    if repo is None or target is None:
        transition(rec.id, "applying", "failed", reason=f"{INTERRUPTED}; no target was recorded")
        return

    sha = vaultio.find_commit_with_trailer(repo, rec.id, since=rec.base_head)
    if sha is not None:  # the commit landed; only the status update was lost
        transition(rec.id, "applying", "applied", commit_sha=sha)
        return

    reason = INTERRUPTED
    ours = rec.content.encode("utf-8")
    old = None if rec.kind == "create" else (rec.base_content or "").encode("utf-8")
    dirfd = vaultio.open_dir_nofollow(target.parent)
    try:
        current = vaultio.read_at(dirfd, target.name)
        now = None if current is None else current[0]
        if now == ours:  # our write is in place: undo it
            vaultio.restore_at(dirfd, target.name, None if old is None else (old, current[1]))
        elif now == old:  # the crash came before the replace: nothing to undo
            pass
        else:  # someone changed the file after the crash: don't overwrite their work
            reason = f"{INTERRUPTED}; the target has changed since, so it was left as is"
    finally:
        os.close(dirfd)
    # apply() stages only paths HEAD doesn't have (creates, untracked drafts),
    # so only those can be left staged by a crash.
    rel = os.path.relpath(target, repo)
    if not vaultio.in_head(repo, rel):
        vaultio.unstage(repo, rel)
    transition(rec.id, "applying", "failed", reason=reason)


# Change sets ------------------------------------------------------------------------------

@dataclass(frozen=True)
class ChangePath:
    target_path: str
    prior: bytes | None
    prior_mode: int | None
    new: bytes | None
    staged: bool


@dataclass(frozen=True)
class ChangeSet:
    id: str
    repo_path: str
    base_head: str | None
    summary: str
    status: str
    status_reason: str | None
    commit_sha: str | None
    paths: tuple[ChangePath, ...]


def begin_changeset(change_id: str, repo: Path, base_head: str | None, summary: str,
                    paths: list[ChangePath]) -> None:
    """Record a change set as applying, with every path's prior and new content, in one transaction."""
    now = _now()
    with closing(connect()) as con:
        con.execute("BEGIN IMMEDIATE")
        try:
            con.execute("INSERT INTO changesets (id, repo_path, base_head, summary, status, created_at, updated_at) "
                        "VALUES (?, ?, ?, ?, 'applying', ?, ?)", (change_id, str(repo), base_head, summary, now, now))
            con.executemany(
                "INSERT INTO changeset_paths (changeset_id, seq, target_path, prior, prior_mode, new, staged) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                [(change_id, i, cp.target_path, cp.prior, cp.prior_mode, cp.new, int(cp.staged))
                 for i, cp in enumerate(paths)])
            con.execute("COMMIT")
        except BaseException:
            con.execute("ROLLBACK")
            raise


def finish_changeset(change_id: str, status: str, *, reason: str | None = None, commit_sha: str | None = None) -> bool:
    if status not in ("applied", "failed"):
        raise ValueError("a change set finishes applied or failed")
    with closing(connect()) as con:
        cur = con.execute("UPDATE changesets SET status = ?, status_reason = ?, commit_sha = ?, updated_at = ? "
                          "WHERE id = ? AND status = 'applying'", (status, reason, commit_sha, _now(), change_id))
        return cur.rowcount == 1


def changesets(status: str | None = None, change_id: str | None = None) -> list[ChangeSet]:
    where, args = [], []
    if status is not None:
        where.append("status = ?")
        args.append(status)
    if change_id is not None:
        where.append("id = ?")
        args.append(change_id)
    sql = "SELECT id, repo_path, base_head, summary, status, status_reason, commit_sha FROM changesets"
    if where:
        sql += " WHERE " + " AND ".join(where)
    with closing(connect()) as con:
        out = []
        for row in con.execute(sql + " ORDER BY id", args).fetchall():
            paths = tuple(ChangePath(t, p, m, n, bool(st)) for t, p, m, n, st in con.execute(
                "SELECT target_path, prior, prior_mode, new, staged FROM changeset_paths WHERE changeset_id = ? "
                "ORDER BY seq", (row[0],)))
            out.append(ChangeSet(*row, paths=paths))
        return out


def _reconcile_changeset(cs: ChangeSet) -> None:
    """Applied if its commit landed; otherwise every path we wrote goes back to its prior content."""
    repo = Path(cs.repo_path)
    sha = vaultio.find_commit_with_trailer(repo, cs.id, since=cs.base_head)
    if sha is not None:
        finish_changeset(cs.id, "applied", commit_sha=sha)
        return
    left = []
    for cp in cs.paths:
        target = Path(cp.target_path)
        dirfd = vaultio.open_dir_nofollow(target.parent)
        try:
            current = vaultio.read_at(dirfd, target.name)
            now = None if current is None else current[0]
            if now == cp.new:  # our write (or delete) is in place: undo it
                prior = None if cp.prior is None else (cp.prior, cp.prior_mode or 0o644)
                vaultio.restore_at(dirfd, target.name, prior)
            elif now != cp.prior:  # changed by someone after the crash: leave it
                left.append(target.name)
        finally:
            os.close(dirfd)
        if cp.staged:
            vaultio.unstage(repo, os.path.relpath(target, repo))
    reason = INTERRUPTED if not left else f"{INTERRUPTED}; changed since, so left as is: {', '.join(left)}"
    finish_changeset(cs.id, "failed", reason=reason)
