# The design-decision gate, questions, /answer, /promote, and several paths in one commit

Part of the build contract ([CLAUDE.md](../../CLAUDE.md)). A section named here that isn't in this file is in [the table](README.md).

## The design-decision gate

**No design choice goes ahead without a precedent or the human's answer.** `daedalus.core.gate`, `daedalus.core.accept`.

**The four categories** are `DESIGN_CATEGORIES` in `daedalus.core.schema`: `schema`, `dependency`, `interface`, `data_source`. Every `AGENTS.md` (both templates and every live vault) names exactly these four in its "Design choices" section, as `` - `name`: ... `` bullets. `tests/test_templates.py::test_agents_md_names_exactly_the_design_categories` checks the templates and every vault in the real registry.

★ **A plan has a fifth, `product`** (commit 26c, `schema.PLAN_CATEGORIES`): something a person using the project would notice, such as a rule, a number, wording, a name, looks, what's saved about people, or what costs money. It's for plans only. An agent that needs one asks the orchestrator, so `AGENTS.md` keeps its four.

**What counts as precedent, and nothing else:**
- an accepted note (`status: accepted`, passing the schema) in the **active** project's `decisions/`;
- an accepted note in the **shared** vault's `practices/`.

**`check_basis(session, category, choice, basis) -> Verdict`.** `basis` is a wikilink or the literal `new`. The verdict is one of three:
- `OK(note, ref)`: the basis is precedent.
- `NEEDS_USER`: the basis was `new`; ask with `ask_user` and stop.
- `REFUSED(reason)`: anything else. The reason says what would make it valid. The refusal kinds:
  - a `proposed`, `draft`, or `superseded` note;
  - any other folder, including shared `lessons/` and `inbox/`;
  - a **pulled** project's decision: it doesn't bind this project, so promote it into a shared practice;
  - a missing, ambiguous, or out-of-scope link (an ambiguous link names its matches and the `[[decisions/x]]` path form);
  - an unknown category;
  - a basis that isn't a wikilink;
  - a note that breaks the schema.

The gate only reads, through `tools.read_note`. `gate.propose_with_basis` is `check_basis` followed by `propose_note`, raising `GateRefused` (a `ProposalError`) unless the verdict is `OK`; the coding loop and plan approval (commits 10–12) call it.

**`find_precedent(topic, category=None)`**, in both daedalus-mcp and the agent:
- It runs an any-word FTS search over the active `decisions/` and the shared `practices/`.
- Only accepted, schema-valid notes are kept, so every result passes `check_basis`.
- It returns at most 10 entries of `(ref, title, status, excerpt)`, where the excerpt is the body's first 300 characters, best match first.
- With `category`, notes that mention it come first.

**`ask_user(question, category, options, context_refs)`** is for the agent only; Claude asks in its own chat.
- It proposes a typed `question` note, `questions/q-<slug>.md`, through the queue, as `source: deepseek`. The `q-` prefix means a question never shares a name with its decision. The note holds:
  - `options`, with at least two distinct;
  - `answered: false`;
  - `related` set to `context_refs`, at least one, under the link rule;
  - a body with the question, `` Category: `x` ``, the numbered options, the context links, and why no precedent applied, from its own `find_precedent` run.
- ★ **A successful `ask_user` ends the agent's turn.** No further model call is made that turn. Later tool calls in the same reply get a "Not run: ask_user ended this turn" result, so the history stays valid. A refused `ask_user` doesn't end the turn: the model can fix it.
- The REPL shows the question and its numbered options at once.

**`/answer <question-id> <option-number | "free text">`:**
1. The answer is validated against the question first.
2. If the question proposal is still pending, it's approved (its own commit).
3. Then **one** commit:
   - it creates `decisions/<slug>.md`, the question's stem without `q-` (`-2`, `-3` … if taken), with `type: decision`, `status: accepted`, and `source: human`;
   - its `related` is `["[[questions/q-<slug>]]"]`;
   - its body holds the question, the category, the decision, and the rejected options;
   - it edits the question to `answered: true`, adds `[[decisions/<slug>]]` to its `related`, and fills `## Answer`.
   - A bare `[[<slug>]]` therefore always means the decision.

Free text rejects every option. An already-answered, rejected, or non-question proposal is refused, as is an unknown id.

**`/promote <inbox-ref> [folder]`** moves an inbox draft into the folder its `type` maps to, in **one** commit that holds the inbox file's deletion and the target's creation:
- `status` becomes `accepted`;
- every other byte stays as it was, `source` included, because acceptance is the status;
- `folder`, if given, must agree with the mapping.

It's refused in these cases:
- the draft has no `type`;
- the target already exists;
- the draft doesn't validate, under the schema and the link rule, against the target type;
- a shared `inbox/` draft isn't a `practice` or `lesson`;
- a project `inbox/` draft is a `practice` or `lesson` (those belong in the shared inbox);
- the note isn't directly in `inbox/`;
- the draft is in a pulled vault.

The inbox deletion is authorized as `PROPOSE` (inbox is where drafts live), and the target as `USER_ACTION`, so the shared `practices/` and `lessons/` are allowed by rule 2.

**Multi-path apply.** `apply.apply_changes(repo, [Change(path, content | None, base_sha256 | None)], summary)` writes N paths and commits them as one, under the OS write lock throughout:
1. **Stale check.** Every path is checked against its `base_sha256`; `None` means the path must not exist yet.
2. **Record.** One `applying` change set goes into `queue.sqlite` (tables `changesets` and `changeset_paths`, queue schema v3), holding every path's prior content, mode, and new content.
3. **Write.** Each path is replaced atomically, or unlinked for a delete, and checked to still resolve to its authorized path.
4. **Commit.** One `git commit --only -- <paths>`: new or untracked paths are `git add`ed first, and deleted tracked paths need no staging. The commit carries `Daedalus-Change: <changeset id>`.
5. **On failure.** A failing commit (a hook included) or any exception restores **every** path, unstages what was staged, and marks the change set `failed`.
6. **Crash recovery.** Every queue open reconciles `applying` change sets like proposals:
   - if a commit with the trailer landed, the set is marked applied;
   - otherwise every path still holding our content is restored, and a path changed since is left alone.

Plan approval (commit 12) uses it to write the plan and its new decisions as one commit; it passes `change_id` (the plan proposal's id), so the proposal and its change set reconcile against the same commit.
