# The build contract's detail

Commit 22e moved the detail out of `CLAUDE.md`, which every session reads in full. The text here was moved unchanged, and it's as binding as before. **A commit that changes how something works changes its section here**, and `CLAUDE.md` only when a rule every session needs changes. A section name is used once: `tests/test_contract.py` checks that, and every link.

Where each section went, in its old order:

| Section | Bytes | Where it is |
|---|---|---|
| Where Daedalus is going (commit 17.0) | 2,012 | [CLAUDE.md](../../CLAUDE.md#where-daedalus-is-going-commit-170), whole |
| ★ Naming contract | 444 | [CLAUDE.md](../../CLAUDE.md#-naming-contract), whole |
| Repo layout | 18,902 | [layout.md](layout.md#repo-layout) |
| Templates are the source of truth | 421 | [vaults.md](vaults.md#templates-are-the-source-of-truth) |
| Path policy | 6,102 | [policy.md](policy.md#path-policy) |
| Search index | 1,196 | [vaults.md](vaults.md#search-index) |
| Frontmatter schema | 2,199 | [vaults.md](vaults.md#frontmatter-schema) |
| Rule | 79 | [CLAUDE.md](../../CLAUDE.md#rule), whole |
| Writes: proposals, the queue, apply | 6,548 | [policy.md](policy.md#writes-proposals-the-queue-apply) |
| daedalus-mcp | 4,750 | [mcp.md](mcp.md#daedalus-mcp) |
| The terminal: `daedalus` | 13,931 | [terminal.md](terminal.md#the-terminal-daedalus) |
| One command layer (commit 14a) | 3,706 | [browser.md](browser.md#one-command-layer-commit-14a) |
| The browser: `daedalus ui` (commit 14a) | 8,339 | [browser.md](browser.md#the-browser-daedalus-ui-commit-14a) |
| Actions through chat (commit 16a) | 6,808 | [chat.md](chat.md#actions-through-chat-commit-16a) |
| One-click approvals (commit 16e) | 3,713 | [chat.md](chat.md#one-click-approvals-commit-16e) |
| Ask about what you select (commits 16d and 21c) | 1,826 | [chat.md](chat.md#ask-about-what-you-select-commits-16d-and-21c) |
| What the page may do (commit 14b) | 5,215 | [browser.md](browser.md#what-the-page-may-do-commit-14b) |
| The words on the page (commit 16c) | 939 | [browser.md](browser.md#the-words-on-the-page-commit-16c) |
| Lint (commit 15) | 4,727 | [lint.md](lint.md#lint-commit-15) |
| The activity feed (commit 17a) | 3,994 | [workspace.md](workspace.md#the-activity-feed-commit-17a) |
| The workspace (commit 17b) | 7,952 | [workspace.md](workspace.md#the-workspace-commit-17b) |
| The strip above the graph (commit 25d) | 1,571 | [workspace.md](workspace.md#the-strip-above-the-graph-commit-25d) |
| A clear graph (commit 23a) | 2,175 | [workspace.md](workspace.md#a-clear-graph-commit-23a) |
| The agents' cards (commit 23b) | 1,677 | [workspace.md](workspace.md#the-agents-cards-commit-23b) |
| An agent's window (commit 25d) | 1,053 | [workspace.md](workspace.md#an-agents-window-commit-25d) |
| Adding an agent (commit 23c) | 1,547 | [workspace.md](workspace.md#adding-an-agent-commit-23c) |
| A new project (commit 26b) | 917 | [workspace.md](workspace.md#a-new-project-commit-26b) |
| The Plans page (commit 20a) | 2,917 | [workspace.md](workspace.md#the-plans-page-commit-20a) |
| What each agent is working from (commit 21b) | 717 | [workspace.md](workspace.md#what-each-agent-is-working-from-commit-21b) |
| Claude on the graph (commit 23f) | 838 | [workspace.md](workspace.md#claude-on-the-graph-commit-23f) |
| Never say what isn't known (commit 22a) | 3,162 | [lint.md](lint.md#never-say-what-isnt-known-commit-22a) |
| Lint once more after a plan's last task (commit 23.0) | 863 | [lint.md](lint.md#lint-once-more-after-a-plans-last-task-commit-230) |
| Fix: errors nobody is working on (commit 21a) | 1,878 | [lint.md](lint.md#fix-errors-nobody-is-working-on-commit-21a) |
| The Obsidian bridge: `/open`, `/here` | 3,381 | [terminal.md](terminal.md#the-obsidian-bridge-open-here) |
| The design-decision gate | 6,369 | [decisions.md](decisions.md#the-design-decision-gate) |
| Uploads: `/add` | 3,939 | [terminal.md](terminal.md#uploads-add) |
| The sandbox: running commands | 10,043 | [sandbox.md](sandbox.md#the-sandbox-running-commands) |
| A web page's commands, checks and packages (commit 26a) | 3,416 | [sandbox.md](sandbox.md#a-web-pages-commands-checks-and-packages-commit-26a) |
| Worktrees and coder mode | 6,830 | [sandbox.md](sandbox.md#worktrees-and-coder-mode) |
| The coding loop: `/goal` | 11,268 | [loop.md](loop.md#the-coding-loop-goal) |
| Tests of a web page (commit 26a) | 731 | [loop.md](loop.md#tests-of-a-web-page-commit-26a) |
| Plans from Claude | 11,006 | [plans.md](plans.md#plans-from-claude) |
| Agent roles (commit 18b) | 3,646 | [agents.md](agents.md#agent-roles-commit-18b) |
| Messages between agents (commit 19a) | 2,576 | [agents.md](agents.md#messages-between-agents-commit-19a) |
| The orchestrator (commit 19b) | 9,292 | [agents.md](agents.md#the-orchestrator-commit-19b) |
| When only the way of working changes (commit 25c) | 2,833 | [agents.md](agents.md#when-only-the-way-of-working-changes-commit-25c) |
| Only what's true right now (commit 24.0) | 2,021 | [agents.md](agents.md#only-whats-true-right-now-commit-240) |
| Working notes without a click (commit 19c) | 1,449 | [agents.md](agents.md#working-notes-without-a-click-commit-19c) |
| Approving a plan | 3,225 | [plans.md](plans.md#approving-a-plan) |
| Running a plan: `/run` | 17,422 | [plans.md](plans.md#running-a-plan-run) |
| The whole suite, once per version of the code (commit 22e) | 1,143 | [plans.md](plans.md#the-whole-suite-once-per-version-of-the-code-commit-22e) |
| The checkup (commit 22e) | 2,075 | [plans.md](plans.md#the-checkup-commit-22e) |
| His idea is the rule (commit 26c) | 5,515 | [idea.md](idea.md#his-idea-is-the-rule-commit-26c) |
| The version actions (commit 25.0) | 5,613 | [versions.md](versions.md#the-version-actions-commit-250) |
| Finished work is added, and he's told (commit 25.0) | 993 | [versions.md](versions.md#finished-work-is-added-and-hes-told-commit-250) |
| The version control agent (commit 25a) | 5,149 | [versions.md](versions.md#the-version-control-agent-commit-25a) |
| The Versions page (commit 25b) | 2,509 | [versions.md](versions.md#the-versions-page-commit-25b) |
| Plain words (commit 23d) | 4,513 | [plain.md](plain.md#plain-words-commit-23d) |
| Everyday words everywhere (commit 25d) | 1,570 | [plain.md](plain.md#everyday-words-everywhere-commit-25d) |
| Options side by side (commit 25c) | 4,075 | [plain.md](plain.md#options-side-by-side-commit-25c) |
| His picks, and asking for changes (commit 23d) | 1,372 | [plain.md](plain.md#his-picks-and-asking-for-changes-commit-23d) |
| The conversation (commit 23e) | 3,264 | [planning.md](planning.md#the-conversation-commit-23e) |
| What the orchestrator objects to (commit 24.0) | 1,454 | [planning.md](planning.md#what-the-orchestrator-objects-to-commit-240) |
| Starting and watching it on the page (commit 23f) | 2,119 | [planning.md](planning.md#starting-and-watching-it-on-the-page-commit-23f) |
| Starting Claude Code (commit 23e) | 2,332 | [planning.md](planning.md#starting-claude-code-commit-23e) |
| When planning pauses (commit 23e) | 1,277 | [planning.md](planning.md#when-planning-pauses-commit-23e) |
| The briefing in Claude's own app, and the read log (commits 13 and 23f) | 4,365 | [mcp.md](mcp.md#the-briefing-in-claudes-own-app-and-the-read-log-commits-13-and-23f) |
