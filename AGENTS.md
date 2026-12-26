# AGENTS.md

Instructions for coding agents working on this repo. `CLAUDE.md` is the build contract, and `docs/spec/` is its detail, by topic. Read `CLAUDE.md`, and the file for what you're changing, before changing behaviour.

(Not to be confused with the `AGENTS.md` inside each vault, which tells Daedalus's own agents how to work in that vault.)

## Setup

```sh
uv sync --extra dev
```

Python with a `src/` layout, built with hatchling. Dependencies are pinned in `uv.lock`, which is committed.

## Test

```sh
uv run pytest            # the default suite
uv run pytest -m sandbox # the live sandbox tests (real sandbox-exec; run on purpose)
```

The JavaScript tests under `tests/web/js/` run inside pytest when Node is installed. All of these must pass before a change is done.

## Rules

- Every invariant gets a test that fails when the invariant is broken. When you add a guard, prove it: break it, watch its test go red, then restore it.
- Use the names in `CLAUDE.md`'s naming contract (`daedalus`, `daedalus-mcp`, `~/.config/daedalus/`, …). Don't invent alternatives.
- Vault structure changes only in `templates/`.
- Paths go through `daedalus.core.policy.authorize`. Deny by default.
- Every slash command lives once, in `daedalus.app.commands`. Front ends only render.
- Never print to stdout in `daedalus-mcp`: stdout carries only JSON-RPC.

## Commits

- Commit only the paths you changed. Never `git add .` or `-a`.
- After every change, add a dated entry to the Log in `CONTEXT.md` (and update Up Next if it moved).
