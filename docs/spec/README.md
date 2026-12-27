# The build contract's detail

Commit 22e moved the detail out of `CLAUDE.md`, which every session reads in full. The text here was moved unchanged, and it's as binding as before. **A commit that changes how something works changes its section here**, and `CLAUDE.md` only when a rule every session needs changes. A section name is used once: `tests/test_contract.py` checks that, and every link.

Where each section went, in its old order:

| Section | Bytes | Where it is |
|---|---|---|
| Where Daedalus is going (commit 17.0) | 2,012 | [CLAUDE.md](../../CLAUDE.md#where-daedalus-is-going-commit-170), whole |
| ★ Naming contract | 444 | [CLAUDE.md](../../CLAUDE.md#-naming-contract), whole |
| Repo layout | 13,955 | [layout.md](layout.md#repo-layout) |
| Templates are the source of truth | 421 | [vaults.md](vaults.md#templates-are-the-source-of-truth) |
| Path policy | 6,102 | [policy.md](policy.md#path-policy) |
| Search index | 742 | [vaults.md](vaults.md#search-index) |
| Frontmatter schema | 2,229 | [vaults.md](vaults.md#frontmatter-schema) |
| Rule | 79 | [CLAUDE.md](../../CLAUDE.md#rule), whole |
| Writes: proposals, the queue, apply | 6,047 | [policy.md](policy.md#writes-proposals-the-queue-apply) |
| daedalus-mcp | 4,492 | [mcp.md](mcp.md#daedalus-mcp) |
| The terminal: `daedalus` | 12,378 | [terminal.md](terminal.md#the-terminal-daedalus) |
| One command layer (commit 14a) | 3,768 | [browser.md](browser.md#one-command-layer-commit-14a) |
| The browser: `daedalus ui` (commit 14a) | 8,192 | [browser.md](browser.md#the-browser-daedalus-ui-commit-14a) |
| Actions through chat (commit 16a) | 6,613 | [chat.md](chat.md#actions-through-chat-commit-16a) |
| One-click approvals (commit 16e) | 3,719 | [chat.md](chat.md#one-click-approvals-commit-16e) |
| The picker (commit 16b) | 2,385 | [chat.md](chat.md#the-picker-commit-16b) |
| Ask about what you select (commits 16d and 21c) | 1,827 | [chat.md](chat.md#ask-about-what-you-select-commits-16d-and-21c) |
| What the page may do (commit 14b) | 4,965 | [browser.md](browser.md#what-the-page-may-do-commit-14b) |
| The words on the page (commit 16c) | 861 | [browser.md](browser.md#the-words-on-the-page-commit-16c) |
| Lint (commit 15) | 4,447 | [lint.md](lint.md#lint-commit-15) |
| The activity feed (commit 17a) | 3,955 | [workspace.md](workspace.md#the-activity-feed-commit-17a) |
| The workspace (commit 17b) | 5,888 | [workspace.md](workspace.md#the-workspace-commit-17b) |
| A clear graph (commit 23a) | 2,030 | [workspace.md](workspace.md#a-clear-graph-commit-23a) |
| The agents' cards (commit 23b) | 1,671 | [workspace.md](workspace.md#the-agents-cards-commit-23b) |
| The Plans page (commit 20a) | 2,593 | [workspace.md](workspace.md#the-plans-page-commit-20a) |
| What Claude sees, and what each agent is working from (commit 21b) | 1,960 | [workspace.md](workspace.md#what-claude-sees-and-what-each-agent-is-working-from-commit-21b) |
| Never say what isn't known (commit 22a) | 1,943 | [lint.md](lint.md#never-say-what-isnt-known-commit-22a) |
| Lint once more after a plan's last task (commit 23.0) | 863 | [lint.md](lint.md#lint-once-more-after-a-plans-last-task-commit-230) |
| Fix: errors nobody is working on (commit 21a) | 1,804 | [lint.md](lint.md#fix-errors-nobody-is-working-on-commit-21a) |
| The Obsidian bridge: `/open`, `/here` | 3,381 | [terminal.md](terminal.md#the-obsidian-bridge-open-here) |
| The design-decision gate | 6,370 | [decisions.md](decisions.md#the-design-decision-gate) |
| Uploads: `/add` | 3,837 | [terminal.md](terminal.md#uploads-add) |
| The sandbox: running commands | 10,031 | [sandbox.md](sandbox.md#the-sandbox-running-commands) |
| Worktrees and coder mode | 5,651 | [sandbox.md](sandbox.md#worktrees-and-coder-mode) |
| The coding loop: `/goal` | 10,521 | [loop.md](loop.md#the-coding-loop-goal) |
| Plans from Claude | 10,083 | [plans.md](plans.md#plans-from-claude) |
| Agent roles (commit 18b) | 3,561 | [agents.md](agents.md#agent-roles-commit-18b) |
| Messages between agents (commit 19a) | 2,576 | [agents.md](agents.md#messages-between-agents-commit-19a) |
| The orchestrator (commit 19b) | 6,655 | [agents.md](agents.md#the-orchestrator-commit-19b) |
| Working notes without a click (commit 19c) | 1,450 | [agents.md](agents.md#working-notes-without-a-click-commit-19c) |
| Approving a plan | 2,883 | [plans.md](plans.md#approving-a-plan) |
| Running a plan: `/run` | 16,991 | [plans.md](plans.md#running-a-plan-run) |
| The whole suite, once per version of the code (commit 22e) | 1,143 | [plans.md](plans.md#the-whole-suite-once-per-version-of-the-code-commit-22e) |
| The checkup (commit 22e) | 1,970 | [plans.md](plans.md#the-checkup-commit-22e) |
| Context sets (commit 13) | 6,906 | [mcp.md](mcp.md#context-sets-commit-13) |
