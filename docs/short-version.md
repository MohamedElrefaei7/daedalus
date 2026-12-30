# Daedalus — spec

The build contract is `CLAUDE.md`, with its detail in `docs/spec/`. This is the short version.

## Goal

A personal knowledge graph plus agents: project knowledge lives in Obsidian vaults, agents read it before they act, and every change they make waits for my approval.

## Non-goals

- A hosted or multi-user service. It runs on my Mac, for me.
- Agents that act on their own authority. They propose; I decide.
- Replacing Obsidian. The vaults stay plain markdown that I edit by hand.

## Parts

| Part | What it does |
|---|---|
| Vaults | One per project (`<repo>/vault/`), plus a shared vault (`~/daedalus/shared/`) of practices and lessons. Typed notes with a fixed frontmatter schema. |
| Safety core (`daedalus.core`) | The path policy (eight rules, deny by default), the proposal queue, atomic path-limited commits, the design-decision gate. |
| `daedalus` | The terminal REPL and `daedalus ui` (a local browser UI), over one shared command layer. A DeepSeek agent chats and, in coder mode, edits code in a worktree. |
| `daedalus-mcp` | An MCP server for the Claude desktop app: Claude reads the vault and the code, and submits plans. |
| Sandbox | Every command an agent runs goes through macOS Seatbelt: no network, no writes outside a temp folder, no reading the home folder. |

## Rules that always hold

1. Agents never write a vault directly. Their changes are proposals in a queue, applied only when I approve them.
2. A design choice needs a precedent (an accepted decision or practice) or my answer.
3. A plan's new decisions become binding only when I approve the plan, and approval writes them in one commit.
4. Agents write code only in their own worktree. Only I merge.
5. Every model call is checked against the daily spending cap before it's sent.
6. Secrets (`.env`, keys, credentials) are never readable by Claude.
7. Every invariant has a test that fails when it's broken.

## Flow

1. I say what I want to build, on the Plans page or to the orchestrator.
2. The orchestrator picks what Claude needs, and the two write the plan. I read it, then approve it, ask for changes, or turn it down.
3. `/run` executes the approved plan's tasks: red test first, then code until it's honestly green, in a sandboxed worktree.
4. I review the branch and merge it.
