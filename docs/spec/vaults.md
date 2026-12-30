# Vault structure, note types and frontmatter, and the search index

Part of the build contract ([CLAUDE.md](../../CLAUDE.md)). A section named here that isn't in this file is in [the table](README.md).

## Templates are the source of truth

`templates/project-vault/` and `templates/shared-vault/` are the source of truth for vault structure: folders, `AGENTS.md`, `.gitignore`, and one note template per type. Change vault structure there and nowhere else. `tests/test_templates.py` guards them. The `SCHEMA` dict in `daedalus.core.schema` validates both the templates and live notes, and must agree with the block below.

★ **`Your idea.md`** (commit 26b, `schema.IDEA`), at the vault's root, is what Mohamed wants the project to be, byte for byte as he wrote it: no frontmatter, and nothing linted in it. Like the other root files it's never a link target. `templates/more-agents/` holds agents he can add when he starts a project. Only he writes it (commit 26c): [idea.md](idea.md).

## Search index

One SQLite FTS5 database per vault at `~/.cache/daedalus/index/<sha1 of vault realpath>.sqlite`, never inside a vault. It's refreshed before each query by walking the vault and comparing each file's `(mtime_ns, size)`. The vault's top-level `templates/` holds templates, not notes: one walk (`index.walk_markdown`) skips it for search, link resolution, backlinks, and `list_notes` alike. A template stays readable by explicit path. ★ **One connection per vault per process, safe from any thread**: `open_index` caches it, opened with `check_same_thread=False`, and every refresh and query holds the index's own lock, because the browser runs each chat turn in a new worker thread (`test_the_index_works_from_any_thread`).

★ **An uploaded file is found by the name he gave it** (commit 24a), with or without its ending, in any case: `search` puts it before every note that only mentions the name and says `uploaded_as`, and a bare name that no note has (`read_note`, `/open`, the drawer) is looked up among the uploads. A note's own name always comes first. Two uploads with one name are both listed, and a bare name then names neither. The graph shows the name he gave it.

## Frontmatter schema

```yaml
# Base keys — required on every note type
type:          # must equal the template's filename stem
status:        # one of: draft, proposed, accepted, superseded
created:       # "{{date}}" in templates, filled by Obsidian
related:       # list of quoted wikilinks
shared_refs:   # list of quoted wikilinks into the shared vault
project_refs:  # list of quoted wikilinks into other projects
source:        # one of: human, deepseek, claude

# Extra required keys by type
component:  code              # list of repo-relative paths that implement it
goal:       done_when, max_iterations, budget_usd, checkin_every, protected
question:   options, answered # answered: false until resolved
plan:       spec, decisions, tasks
practice:   applies_to
lesson:     applies_to
agent:      name, specialty, owns, can_run # status: active or paused; no shared_refs or project_refs; only the human writes one
```

**`code:` on any note** (commit 13). `code` was a component's required key. Since commit 13 any note may carry it: a YAML list of paths, files or folders, relative to the project's checkout. Each path is checked when the note is proposed, and again when the proposal is applied. It's refused if it's absolute, escapes with `..`, is under `.git` or `.obsidian`, is under the checkout's `vault/`, or matches the secrets list. A path that doesn't exist yet is only a warning (`tools.code_link_problems`), because a note can describe code that's coming; dangling `code:` links are commit 15's lint. `where_is` and `read_context`'s manifest use these links. `code` was already in `LIST_KEYS` and in every `types.json` (`multitext`), so it's still nine list keys and no vault changed.

**List-valued keys must be YAML lists:** `related`, `shared_refs`, `project_refs`, `protected`, `code`, `options`, `applies_to`, `owns`, `can_run`, `decisions`, and `tasks` (`schema.LIST_KEYS`). A string fails, even one that looks like `["x"]`, and so does a list item that is a whole list typed into one item (what Obsidian's Properties panel writes when the property's type isn't List). Both errors say to set the Obsidian property type to List and add each entry as its own item.
