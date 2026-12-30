"""Lint (commit 15): every way a vault, or the code its notes point at, breaks the rules the rest of daedalus relies
on. ★ It only reads: no file is written, no proposal made, nothing committed.

It covers the active project's vault, the shared vault, and the project's checkout where ``code:`` links point,
and every note in them, whether it came through a proposal or was written by hand in Obsidian (hand-written notes
are the reason it exists). Notes on the secrets deny list are linted too: lint is local, and nothing goes to a
model.

Each check is a generator registered with ``@check(id, severity)`` and yields ``Finding``s: the check id, a
severity (``error``, ``warning`` or ``info``), the vault and path, a line where there is one, a message, and a
suggested fix in plain text. Nothing is fixed automatically: a fix needs a ``source``, and lint is neither Claude
nor DeepSeek.
"""

from __future__ import annotations

import datetime as dt
import difflib
import json
import os
import re
import subprocess
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Iterator

from . import activity, index, links, roles, schema
from .lifecycle import OBSIDIAN_TYPES, OBSIDIAN_TYPES_FILE, TEMPLATES
from .notes import load_frontmatter, split_frontmatter
from .policy import secret_match
from .registry import SHARED_NAME, Registry
from .schema import LINK_KEYS, LIST_KEYS, PROJECT_TYPED_FOLDERS, SHARED_TYPED_FOLDERS, STRING_LIST_KEYS
from .vaultio import head_or_none

SEVERITIES = ("error", "warning", "info")
LINK_CHECKS = ("link-dangling", "link-ambiguous", "link-root")  # also run by apply on the note it writes (16.0)
PLAN_NAME = re.compile(r"^([a-z0-9][a-z0-9_-]*)-v(\d+)\.md$")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


@dataclass(frozen=True, order=True)
class Finding:
    vault: str
    path: str  # relative to the vault's root ("" for the vault itself; the checkout's own paths start with "../")
    line: int | None
    check: str
    severity: str
    message: str
    fix: str
    code: str = ""  # the checkout path a ``code:`` finding is about (commit 18c: whose card it goes on)

    def as_dict(self) -> dict[str, Any]:
        return {k: v for k, v in asdict(self).items() if k != "code"}


@dataclass
class Doc:
    """One markdown file in a vault, parsed once."""

    vault: str
    root: Path
    rel: str
    text: str
    raw_fm: str | None
    fm: dict[str, Any]
    fm_error: str | None
    body: str
    body_line: int  # the 1-based line where the body starts

    @property
    def folder(self) -> str:
        return self.rel.split("/", 1)[0] if "/" in self.rel else ""

    @property
    def stem(self) -> str:
        return self.rel.rsplit("/", 1)[-1][:-3]

    @property
    def typed(self) -> str | None:
        """The type the note must have: its folder's, or the one it declares (an inbox draft)."""
        folders = SHARED_TYPED_FOLDERS if self.vault == SHARED_NAME else PROJECT_TYPED_FOLDERS
        if "/" in self.rel and self.folder in folders:
            return folders[self.folder]
        declared = self.fm.get("type") if isinstance(self.fm, dict) else None
        return declared if isinstance(declared, str) and self.folder not in ("", "logs", "sources") else None

    def key_line(self, key: str) -> int | None:
        if self.raw_fm is None:
            return None
        for i, line in enumerate(self.raw_fm.splitlines(), start=2):  # line 1 is the opening ---
            if line.startswith(f"{key}:"):
                return i
        return None

    def body_line_of(self, offset: int) -> int:
        return self.body_line + self.body.count("\n", 0, offset)


@dataclass
class Vault:
    name: str
    root: Path
    repo: Path | None  # a project's checkout; None for the shared vault
    kind: str  # "project" or "shared"


@dataclass
class Context:
    registry: Registry
    vaults: list[Vault]
    docs: list[Doc]
    catalogs: dict[str, links.Catalog]  # every registered vault's notes, for resolution
    template_rels: dict[str, set[str]]  # each linted vault's templates/, for link-root
    head_files: dict[str, set[str]] = field(default_factory=dict)  # each project's tracked files on HEAD

    def resolve(self, doc: Doc, target: str, key: str = "body") -> links.Resolution:
        projects = [n for n in self.registry.projects]
        scope = links.link_scope(key, doc.vault, projects, SHARED_NAME)
        return links.resolve(target, [self.catalogs[v] for v in scope if v in self.catalogs])

    def doc(self, vault: str, rel: str) -> Doc | None:
        for d in self.docs:
            if d.vault == vault and d.rel == rel:
                return d
        return None


Check = Callable[[Context], Iterator[Finding]]
CHECKS: dict[str, tuple[str, Check]] = {}


def check(check_id: str, severity: str) -> Callable[[Check], Check]:
    def register(fn: Check) -> Check:
        CHECKS[check_id] = (severity, fn)
        return fn
    return register


def _f(check_id: str, doc_or_vault: Doc | Vault | str, path: str, line: int | None, message: str, fix: str,
       severity: str | None = None, code: str = "") -> Finding:
    vault = doc_or_vault if isinstance(doc_or_vault, str) else doc_or_vault.vault if isinstance(doc_or_vault, Doc) \
        else doc_or_vault.name
    return Finding(vault, path, line, check_id, severity or CHECKS[check_id][0], message, fix, code)


# Reading -------------------------------------------------------------------------------------------------

def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=60,
                          env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0"})
    return proc.stdout if proc.returncode == 0 else ""


@lru_cache(maxsize=16)
def _files_at(repo: Path, sha: str) -> frozenset[str]:
    """The files a commit has. A commit never changes, so git is asked once for each."""
    if not (found := frozenset(p for p in _git(repo, "ls-tree", "-r", "--name-only", sha).splitlines() if p)):
        raise LookupError(sha)  # an empty commit, or git couldn't say: never kept
    return found


def _head_files(repo: Path) -> set[str]:
    try:
        return set(_files_at(repo, sha)) if (sha := head_or_none(repo)) else set()
    except LookupError:
        return set()


def _parse(vault: str, root: Path, rel: str) -> Doc | None:
    try:
        text = (root / rel).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    raw, body = split_frontmatter(text)
    fm, error = (load_frontmatter(raw) if raw is not None else ({}, None))
    body_line = text.count("\n", 0, len(text) - len(body)) + 1 if raw is not None else 1
    return Doc(vault, root, rel, text, raw, fm if isinstance(fm, dict) else {}, error, body, body_line)


def _templates_dir(kind: str) -> Path:
    return TEMPLATES / ("shared-vault" if kind == "shared" else "project-vault") / "templates"


def context(registry: Registry, projects: list[str], shared: bool = True) -> Context:
    """Everything the checks read, gathered once: the linted vaults' notes, every registered vault's catalog (so
    project_refs resolve), and each project's tracked files on HEAD."""
    vaults = [Vault(p, registry.projects[p], registry.repos.get(p), "project") for p in projects]
    if shared:
        vaults.append(Vault(SHARED_NAME, registry.shared, None, "shared"))
    catalogs = {SHARED_NAME: links.Catalog.build(SHARED_NAME, (r for r, _ in index.walk_markdown(registry.shared)))}
    for name, root in registry.projects.items():
        catalogs[name] = links.Catalog.build(name, (r for r, _ in index.walk_markdown(root)))
    docs: list[Doc] = []
    template_rels: dict[str, set[str]] = {}
    for v in vaults:
        for rel in catalogs[v.name].rels:
            d = _parse(v.name, v.root, rel)
            if d is not None and rel != schema.IDEA:  # ★ his own words, as he wrote them: nothing in them is an error (commit 26b)
                docs.append(d)
        tdir = v.root / "templates"
        template_rels[v.name] = {f"templates/{p.name}" for p in tdir.glob("*.md")} if tdir.is_dir() else set()
    ctx = Context(registry, vaults, docs, catalogs, template_rels)
    for v in vaults:
        if v.repo is not None:
            ctx.head_files[v.name] = _head_files(v.repo)
    return ctx


def run(ctx: Context, only: set[str] | None = None) -> list[Finding]:
    out: list[Finding] = []
    for check_id, (_severity, fn) in CHECKS.items():
        if only is None or check_id in only:
            out.extend(fn(ctx))
    return sorted(out, key=lambda f: (SEVERITIES.index(f.severity), f.vault, f.path, f.line or 0, f.check))


def lint(registry: Registry, project: str | None, *, everything: bool = False) -> list[Finding]:
    """The findings for ``project`` (its vault, the shared vault, its checkout), or with ``everything`` for every
    registered project and the shared vault."""
    projects = sorted(registry.projects) if everything else [project] if project else []
    with activity.action(None, "lint", "folder", f"{project}:" if project else ".", project=project):
        return run(context(registry, projects))


# Links ---------------------------------------------------------------------------------------------------

def _links(ctx: Context) -> Iterator[tuple[Doc, str, int | None, str, links.Resolution]]:
    """Every wikilink in every note but sources/ (converted documents, not notes): (doc, target, line, key,
    resolution)."""
    for d in ctx.docs:
        if d.folder == "sources":
            continue
        for key in LINK_KEYS:
            value = d.fm.get(key)
            for item in value if isinstance(value, list) else []:
                if isinstance(item, str):
                    for link in links.scan(item, key):
                        yield d, link.target, d.key_line(key), key, ctx.resolve(d, link.target, key)
        body = links.strip_code(d.body)
        for m in links.WIKILINK.finditer(body):
            link = links.parse_link(m.group(1))
            if link is not None:
                yield d, link.target, d.body_line_of(m.start()), "body", ctx.resolve(d, link.target)


def _template_target(ctx: Context, d: Doc, target: str) -> bool:
    """True if the link names one of the vault's templates (templates/ isn't notes, so it resolves to nothing)."""
    t = target.strip().strip("/").casefold().removesuffix(".md")
    if t.startswith("templates/"):
        return True
    return t in {rel.casefold()[len("templates/"):-3] for rel in ctx.template_rels.get(d.vault, set())}


@check("link-dangling", "error")
def link_dangling(ctx: Context) -> Iterator[Finding]:
    for d, target, line, key, res in _links(ctx):
        if not res.matches and not _template_target(ctx, d, target):
            where = "the body" if key == "body" else key
            elsewhere = links.resolve(target, ctx.catalogs.values()).matches  # the note exists, out of this key's reach
            if elsewhere:
                m = elsewhere[0]
                into = "shared_refs" if m.vault == SHARED_NAME else "project_refs"
                fix = (f"it's {m.vault}:{m.rel_path}, which {where} can't reach: link it from {into} instead "
                       f"(\"[[{links._strip_md(m.rel_path).rsplit('/', 1)[-1]}]]\")")
            else:
                fix = "fix the link's name, or create the note it means"
            yield _f("link-dangling", d, d.rel, line, f"[[{target}]] in {where} resolves to no note in its scope", fix)


@check("link-ambiguous", "error")
def link_ambiguous(ctx: Context) -> Iterator[Finding]:
    for d, target, line, _key, res in _links(ctx):
        if res.ambiguous:
            forms = ", ".join(f"[[{links._strip_md(m.rel_path)}]]" for m in res.matches)
            yield _f("link-ambiguous", d, d.rel, line, f"[[{target}]] matches {len(res.matches)} notes: {forms}",
                     f"use the path form, e.g. {forms.split(', ')[0]}")


@check("link-root", "error")
def link_root(ctx: Context) -> Iterator[Finding]:
    for d, target, line, _key, res in _links(ctx):
        roots = [m for m in res.matches if m.rel_path in schema.ROOT_FILES]
        if roots or (not res.matches and _template_target(ctx, d, target)):
            what = roots[0].rel_path if roots else "a template"
            yield _f("link-root", d, d.rel, line, f"[[{target}]] links {what}, which is never a link target",
                     "link the note the root file or template describes instead, or remove the link")


# Frontmatter ---------------------------------------------------------------------------------------------

def _typed(ctx: Context) -> Iterator[Doc]:
    for d in ctx.docs:
        if d.typed and d.raw_fm is not None and d.fm_error is None:
            yield d


def _looks_like_a_list(item: str) -> bool:
    s = item.strip()
    if not (s.startswith("[") and s.endswith("]")):
        return False
    try:
        return isinstance(json.loads(s), list)
    except ValueError:
        return False


@check("fm-list", "error")
def fm_list(ctx: Context) -> Iterator[Finding]:
    fix = ("in Obsidian, set the property's type to List (right-click → Property type → List), then add each entry "
           "as its own item")
    for d in _typed(ctx):
        for key in LIST_KEYS:
            if key not in d.fm:
                continue
            value = d.fm[key]
            if not isinstance(value, list):
                yield _f("fm-list", d, d.rel, d.key_line(key), f"'{key}' isn't a YAML list ({type(value).__name__})",
                         fix)
            elif key in STRING_LIST_KEYS:
                bad = [i for i in value if not isinstance(i, str)]
                typed_in = [i for i in value if isinstance(i, str) and _looks_like_a_list(i)]
                if bad:
                    yield _f("fm-list", d, d.rel, d.key_line(key), f"'{key}' has non-string item(s) {bad!r}",
                             "quote each item; quote wikilinks, e.g. \"[[name]]\"")
                if typed_in:
                    yield _f("fm-list", d, d.rel, d.key_line(key),
                             f"'{key}' has {typed_in[0]!r} as one item: a whole list typed into one", fix)


def _template_keys() -> dict[str, list[str]]:
    """The required keys of each note type, from the package templates' frontmatter."""
    out: dict[str, list[str]] = {}
    for kind in ("project", "shared"):
        for path in sorted(_templates_dir(kind).glob("*.md")):
            raw, _ = split_frontmatter(path.read_text(encoding="utf-8"))
            if raw is None:
                continue
            fm, _ = load_frontmatter(raw.replace('"{{date}}"', '"2000-01-01"'))
            out[path.stem] = list(fm) if isinstance(fm, dict) else []
    return out


@check("fm-required", "error")
def fm_required(ctx: Context) -> Iterator[Finding]:
    keys = _template_keys()
    for d in _typed(ctx):
        need = keys.get(d.typed) or schema.required_keys(d.typed)
        missing = [k for k in need if k not in d.fm and not schema.spared(k, d.fm)]
        if missing:
            yield _f("fm-required", d, d.rel, 1, f"a {d.typed} note needs {', '.join(missing)}",
                     f"add the missing propert{'y' if len(missing) == 1 else 'ies'} (see templates/{d.typed}.md)")


@check("fm-value", "error")
def fm_value(ctx: Context) -> Iterator[Finding]:
    for d in _typed(ctx):
        created = d.fm.get("created")
        if "created" in d.fm and not (isinstance(created, dt.date) or (isinstance(created, str)
                                                                       and DATE.match(created.strip()))):
            yield _f("fm-value", d, d.rel, d.key_line("created"), f"'created' is {created!r}, not a date",
                     "set created to a date (YYYY-MM-DD); Obsidian's Date property writes one")
        for key, allowed in schema.enums(d.typed).items():
            if key in d.fm and d.fm[key] not in allowed:
                yield _f("fm-value", d, d.rel, d.key_line(key), f"'{key}' is {d.fm[key]!r}",
                         f"use one of {', '.join(allowed)}")
        if "type" in d.fm and d.fm["type"] != d.typed:
            yield _f("fm-value", d, d.rel, d.key_line("type"), f"'type' is {d.fm['type']!r} in a {d.typed} folder",
                     f"set type to {d.typed}, or move the note")


# Names ---------------------------------------------------------------------------------------------------

@check("name-question", "error")
def name_question(ctx: Context) -> Iterator[Finding]:
    for d in ctx.docs:
        if d.typed == "question" and not d.stem.startswith("q-"):
            yield _f("name-question", d, d.rel, None, f"question {d.stem} doesn't start with q-",
                     f"rename it q-{d.stem}.md, so it never shares a name with its decision")


@check("name-plan", "error")
def name_plan(ctx: Context) -> Iterator[Finding]:
    for d in ctx.docs:
        if d.folder != "plans" or d.vault == SHARED_NAME:
            continue
        m = PLAN_NAME.match(d.rel.split("/", 1)[1])
        if m is None:
            yield _f("name-plan", d, d.rel, None, f"{d.rel} isn't named <slug>-v<N>.md",
                     "plans are written by approval as plans/<slug>-v<N>.md; rename it to that form")
            continue
        title = next((ln for ln in d.body.splitlines() if ln.startswith("# ")), None)
        own = d.fm.get("title") if isinstance(d.fm, dict) else None
        # Commit 16c: a plan with its own title has it as its H1; one from before keeps "# <slug> v<N>".
        want = (f"# {' '.join(own.split())}" if isinstance(own, str) and own.strip() and "\n" not in own.strip()
                else f"# {m.group(1)} v{m.group(2)}")
        if title is None or title.strip() != want:
            line = d.body_line_of(d.body.find(title)) if title else None
            yield _f("name-plan", d, d.rel, line, f"the title is {title!r}, not {want!r}", f"make the title {want}")


# Roles ---------------------------------------------------------------------------------------------------

def _given(ctx: Context, vault: str) -> dict[str, str]:
    """Each agent an accepted plan gives a task that a command checks: the first such plan."""
    out: dict[str, str] = {}
    for d in ctx.docs:
        if d.vault == vault and d.folder == "plans" and isinstance(d.fm, dict) and d.fm.get("status") == "accepted":
            for t in d.fm.get("tasks") if isinstance(d.fm.get("tasks"), list) else []:
                if isinstance(t, dict) and isinstance(t.get("agent"), str) and t.get("done_when"):
                    out.setdefault(t["agent"], d.stem)
    return out


@check("role", "error")
def role(ctx: Context) -> Iterator[Finding]:
    """What only an agent's note can get wrong, and a project with no orchestrator."""
    for v in ctx.vaults:
        if v.kind != "project" or v.repo is None:
            continue
        allow = roles.allowed_programs(v.repo)
        mine = [d for d in ctx.docs if d.vault == v.name and d.folder == roles.FOLDER]
        given = _given(ctx, v.name)
        for d in mine:
            if d.rel.count("/") > 1:
                yield _f("role", d, d.rel, None, "an agent's note must be directly in agents/", "move it up a folder")
            elif d.raw_fm is not None and d.fm_error is None:
                for problem in roles.role_problems(d.stem, d.fm, d.body, allow):
                    yield _f("role", d, d.rel, None, problem, "change the note in Obsidian; the agent does no work "
                                                              "until it's right")
                if d.stem in given and not d.fm.get("can_run"):
                    yield _f("role", d, d.rel, None, f"can_run is empty, and {given[d.stem]} gives {d.stem} a task that's checked by "
                                                     "running a command", "add the program to can_run, e.g. pytest")
        if not any(d.rel == f"{roles.FOLDER}/{roles.ORCHESTRATOR}.md" for d in mine):
            yield _f("role", v, f"{roles.FOLDER}/{roles.ORCHESTRATOR}.md", None, "the orchestrator has no note",
                     "copy it from the package's templates/project-vault/agents/")


# Precedent -----------------------------------------------------------------------------------------------

def _wikilink(value: Any) -> str | None:
    if isinstance(value, str):
        found = links.scan(value)
        return found[0].target if found else None
    return None


@check("precedent", "error")
def precedent(ctx: Context) -> Iterator[Finding]:
    """An accepted plan's spec, its decisions' notes, and the decisions it cites must resolve; a cited decision must
    be accepted. (Decision notes have no basis field: where one came from is in its related links, which the link
    checks cover.)"""
    for d in _typed(ctx):
        if d.typed != "plan" or d.fm.get("status") != "accepted":
            continue
        spec = _wikilink(d.fm.get("spec"))
        if (spec is None or not ctx.resolve(d, spec).resolved) and not (spec is None and d.fm.get("asked")):  # one from his own words has none
            yield _f("precedent", d, d.rel, d.key_line("spec"), f"the spec {d.fm.get('spec')!r} doesn't resolve",
                     "point spec at the note the plan was written to, or restore that note")
        for i, dec in enumerate(d.fm.get("decisions") or [], 1):
            if not isinstance(dec, dict):
                continue
            note = _wikilink(dec.get("note"))
            if "note" in dec and (note is None or not ctx.resolve(d, note).resolved):
                yield _f("precedent", d, d.rel, d.key_line("decisions"),
                         f"decision {i}'s note {dec.get('note')!r} doesn't resolve",
                         "restore the decision note approval wrote, or fix the link")
            basis = dec.get("basis")
            target = _wikilink(basis)
            if target is None:
                continue
            res = ctx.resolve(d, target)
            if not res.resolved:
                yield _f("precedent", d, d.rel, d.key_line("decisions"), f"decision {i}'s basis {basis!r} doesn't "
                         "resolve", "restore the decision or practice it cites, or fix the link")
                continue
            cited = ctx.doc(res.matches[0].vault, res.matches[0].rel_path) or _parse(
                res.matches[0].vault, ctx.registry.shared if res.matches[0].vault == SHARED_NAME else
                ctx.registry.projects[res.matches[0].vault], res.matches[0].rel_path)
            if cited is not None and cited.fm.get("status") != "accepted":
                yield _f("precedent", d, d.rel, d.key_line("decisions"),
                         f"decision {i} cites {basis}, which is {cited.fm.get('status')!r}, not accepted",
                         "accept the cited decision (or practice), or revise the plan")


# Code links ----------------------------------------------------------------------------------------------

def _code_links(ctx: Context) -> Iterator[tuple[Doc, Vault, str, list[str]]]:
    by_name = {v.name: v for v in ctx.vaults}
    for d in ctx.docs:
        value = d.fm.get("code")
        if not isinstance(value, list):
            continue
        for raw in value:
            if isinstance(raw, str) and raw.strip():
                parts = [s for s in raw.strip().replace("\\", "/").split("/") if s not in ("", ".")]
                yield d, by_name[d.vault], raw, parts


@check("code-forbidden", "error")
def code_forbidden(ctx: Context) -> Iterator[Finding]:
    for d, v, raw, parts in _code_links(ctx):
        folded = [s.casefold() for s in parts]
        vault_dir = (os.path.relpath(v.root, v.repo).replace(os.sep, "/").casefold() if v.repo else "vault")
        why = None
        if raw.strip().startswith("/") or os.path.isabs(raw.strip()) or re.match(r"^[A-Za-z]:[\\/]", raw.strip()):
            why = "is absolute"
        elif ".." in parts:
            why = "escapes the checkout with '..'"
        elif ".git" in folded or ".obsidian" in folded:
            why = "is under .git or .obsidian"
        elif folded and folded[0] == vault_dir:
            why = f"is under the checkout's {vault_dir}/"
        elif (hit := secret_match("/".join(parts))) is not None:
            why = f"matches the secrets deny list ('{hit[0]}', {hit[1]})"
        if why:
            yield _f("code-forbidden", d, d.rel, d.key_line("code"), f"code: {raw!r} {why}",
                     "link the code by a path relative to the checkout, outside its vault/, .git and secrets",
                     code="/".join(parts))


@check("code-dangling", "warning")
def code_dangling(ctx: Context) -> Iterator[Finding]:
    for d, v, raw, parts in _code_links(ctx):
        if v.repo is None or ".." in parts or raw.strip().startswith("/"):
            continue
        path = "/".join(parts)
        files = ctx.head_files.get(v.name, set())
        if path and path not in files and not any(f.startswith(path.rstrip("/") + "/") for f in files):
            yield _f("code-dangling", d, d.rel, d.key_line("code"), f"code: {raw!r} doesn't exist on main",
                     "fix the path, or leave it if the code is still coming", code=path)


# Sections ------------------------------------------------------------------------------------------------

@check("section-empty", "warning")
def section_empty(ctx: Context) -> Iterator[Finding]:
    for d in ctx.docs:
        if d.typed != "decision":
            continue
        lines = d.body.splitlines()
        heads = [i for i, ln in enumerate(lines) if ln.startswith("## ")]
        for n, i in enumerate(heads):
            end = heads[n + 1] if n + 1 < len(heads) else len(lines)
            if not "".join(lines[i + 1:end]).strip():
                yield _f("section-empty", d, d.rel, d.body_line + i,
                         f"the section {lines[i][3:].strip()!r} is empty", "write it, or say why it's empty")


# The vault itself ----------------------------------------------------------------------------------------

@check("types-json", "error")
def types_json(ctx: Context) -> Iterator[Finding]:
    """What daedalus needs in .obsidian/types.json, never its exact bytes: Obsidian rewrites the file whenever
    Mohamed adds a property, and an extra property is fine (info)."""
    for v in ctx.vaults:
        path = v.root / OBSIDIAN_TYPES_FILE
        try:
            types = json.loads(path.read_text(encoding="utf-8")).get("types", {})
        except FileNotFoundError:
            yield _f("types-json", v, OBSIDIAN_TYPES_FILE, None, "types.json is missing",
                     "open the vault in Obsidian and set created to Date and each list property to List")
            continue
        except (OSError, ValueError, AttributeError) as e:
            yield _f("types-json", v, OBSIDIAN_TYPES_FILE, None, f"types.json can't be read ({e})",
                     "restore it from git")
            continue
        for key, want in OBSIDIAN_TYPES.items():
            if types.get(key) != want:
                got = "missing" if key not in types else f"{types[key]!r}"
                yield _f("types-json", v, OBSIDIAN_TYPES_FILE, None, f"'{key}' is {got}, not {want!r}",
                         f"in Obsidian, set the {key} property's type to {'Date' if want == 'date' else 'List'}")
        extra = sorted(set(types) - set(OBSIDIAN_TYPES))
        if extra:
            yield _f("types-json", v, OBSIDIAN_TYPES_FILE, None, f"extra properties: {', '.join(extra)}",
                     "nothing to do: properties you added in Obsidian are fine", severity="info")


@check("template-drift", "info")
def template_drift(ctx: Context) -> Iterator[Finding]:
    for v in ctx.vaults:
        for pkg in sorted(_templates_dir(v.kind).glob("*.md")):
            mine = v.root / "templates" / pkg.name
            if not mine.is_file():
                yield _f("template-drift", v, f"templates/{pkg.name}", None, "missing; the package has it",
                         f"copy it from the package's templates/{v.kind}-vault/templates/")
                continue
            a, b = pkg.read_text(encoding="utf-8").splitlines(), mine.read_text(encoding="utf-8").splitlines()
            if a == b:
                continue
            diff = list(difflib.unified_diff(a, b, lineterm="", n=0))
            plus = sum(1 for x in diff if x.startswith("+") and not x.startswith("+++"))
            minus = sum(1 for x in diff if x.startswith("-") and not x.startswith("---"))
            yield _f("template-drift", v, f"templates/{pkg.name}", None,
                     f"differs from the package's template (+{plus} −{minus} lines)",
                     "keep it if the change is yours on purpose; else copy the package's version")


@check("vault-shape", "error")
def vault_shape(ctx: Context) -> Iterator[Finding]:
    for v in ctx.vaults:
        if v.repo is not None and (v.repo / ".obsidian").exists():
            yield _f("vault-shape", v, "../.obsidian", None, f"{v.repo} has .obsidian at its root: the checkout "
                     "was opened as a vault", "open the vault/ folder in Obsidian instead, and remove the root .obsidian")
        for dirpath, dirnames, filenames in os.walk(v.root, followlinks=False):
            here = Path(dirpath)
            rel_dir = os.path.relpath(here, v.root)
            for name in list(dirnames) + filenames:
                p = here / name
                rel = name if rel_dir == "." else f"{rel_dir}/{name}"
                if p.is_symlink():
                    yield _f("vault-shape", v, rel, None, f"{rel} is a symlink", "replace it with the real file")
                elif name == ".git" and not (rel_dir == "." and v.kind == "shared"):
                    yield _f("vault-shape", v, rel, None, f"{rel}: a .git inside the vault",
                             "remove it: the vault lives in its project's repo")
            dirnames[:] = [n for n in dirnames if n != ".git" and not (here / n).is_symlink()]


@check("note-stray", "error")
def note_stray(ctx: Context) -> Iterator[Finding]:
    """An empty note (zero bytes, or whitespace only) that a link resolves to (error), or that nothing links to
    (warning); and a written note at the vault's root beside its root files (warning). A note with only
    frontmatter isn't empty: it's a note started from a template. Found live: clicking a link that leads nowhere in
    Obsidian creates an empty note of that name at the root, and the link then resolves to it, so a dangling link
    stops being reported without being fixed."""
    linked: dict[tuple[str, str], int] = {}
    for d, _target, _line, _key, res in _links(ctx):
        for m in res.matches:
            if (m.vault, m.rel_path) != (d.vault, d.rel):
                linked[(m.vault, m.rel_path)] = linked.get((m.vault, m.rel_path), 0) + 1
    for d in ctx.docs:
        n = linked.get((d.vault, d.rel), 0)
        if not d.text.strip():
            if n:
                yield _f("note-stray", d, d.rel, None,
                         f"the note is empty; {n} link{'s' if n != 1 else ''} resolve{'s' if n == 1 else ''} to it",
                         "delete it: Obsidian makes an empty note when you click a link that leads nowhere. Then "
                         "lint again to see the links it was hiding")
            else:
                yield _f("note-stray", d, d.rel, None, "the note is empty, and nothing links to it",
                         "delete it, or write it", severity="warning")
        elif d.folder == "" and d.rel not in schema.ROOT_FILES:
            yield _f("note-stray", d, d.rel, None, "a note at the vault's root, outside every folder",
                     "move it into the folder for its type, or into inbox/", severity="warning")


def note_link_findings(registry: Registry, vault: str, rel_path: str, content: str) -> list[Finding]:
    """Lint's link checks (``LINK_CHECKS``) on one note as it's about to be written: ``content`` at
    ``vault:rel_path``, resolved against every registered vault as it is now, plus this note itself. Apply uses it,
    so the link checker is one, used in two places (commit 16.0)."""
    roots = {SHARED_NAME: registry.shared, **registry.projects}
    if vault not in roots or not rel_path.endswith(".md"):
        return []
    catalogs = {}
    for name, root in roots.items():
        rels = {r for r, _ in index.walk_markdown(root)}
        if name == vault:
            rels.add(rel_path)
        catalogs[name] = links.Catalog.build(name, rels)
    raw, body = split_frontmatter(content)
    fm, error = (load_frontmatter(raw) if raw is not None else ({}, None))
    body_line = content.count("\n", 0, len(content) - len(body)) + 1 if raw is not None else 1
    doc = Doc(vault, roots[vault], rel_path, content, raw, fm if isinstance(fm, dict) else {}, error, body, body_line)
    tdir = roots[vault] / "templates"
    template_rels = {vault: {f"templates/{p.name}" for p in tdir.glob("*.md")} if tdir.is_dir() else set()}
    kind = "shared" if vault == SHARED_NAME else "project"
    ctx = Context(registry, [Vault(vault, roots[vault], registry.repos.get(vault), kind)], [doc], catalogs,
                  template_rels)
    return [f for f in run(ctx, only=set(LINK_CHECKS)) if f.severity == "error"]


def note_link_errors(registry: Registry, vault: str, rel_path: str, content: str) -> list[str]:
    """The same findings as text for a refusal: each with its line and lint's own fix."""
    return [f"{'line ' + str(f.line) + ': ' if f.line else ''}{f.check}: {f.message}; fix: {f.fix}"
            for f in note_link_findings(registry, vault, rel_path, content)]


__all__ = ["Finding", "CHECKS", "SEVERITIES", "LINK_CHECKS", "lint", "run", "context", "note_link_findings",
           "note_link_errors"]


# Reporting -----------------------------------------------------------------------------------------------

def summary(findings: list[Finding]) -> str:
    n = {s: sum(f.severity == s for f in findings) for s in SEVERITIES}
    return (f"{n['error']} error{'s' if n['error'] != 1 else ''}, {n['warning']} warning{'s' if n['warning'] != 1 else ''}, "
            f"{n['info']} info")


def report(findings: list[Finding]) -> list[tuple[str, str]]:
    """The findings as lines for a person, grouped by severity, then by file: (text, severity or "")."""
    out: list[tuple[str, str]] = []
    for sev in SEVERITIES:
        group = [f for f in findings if f.severity == sev]
        if not group:
            continue
        out.append((f"{sev}s ({len(group)})" if sev != "info" else f"info ({len(group)})", sev))
        last = None
        for f in group:
            where = f"{f.vault}:{f.path}"
            if where != last:
                out.append((f"  {where}", ""))
                last = where
            out.append((f"    {f'line {f.line}' if f.line else 'file':>9}  {f.check}  {f.message}", sev))
            out.append((f"               fix: {f.fix}", ""))
    out.append((f"{summary(findings)} · lint only reads: nothing was written", ""))
    return out
