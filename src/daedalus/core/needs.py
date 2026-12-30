"""What a plan needs that the project doesn't have yet (commit 26a): packages, and checks.

    packages:
      - {name: vitest, for: A tool for testing the page, from: npm}
    checks:
      - {name: The page's tests, kind: test, run: vitest run, covers: ["web/**/*.js"]}

★ They're in the plan because approving the plan is what allows them. ``for`` is what Mohamed reads; the name is under "More detail". One that
turns up later is a question for him (``need_package``), never something an agent adds: daedalus.toml, the locks and what a package file
depends on aren't theirs to write.

Pure: ``sandbox.adding`` writes the files.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from . import checks, plain

if TYPE_CHECKING:
    from daedalus.sandbox.config import ProjectConfig

NPM, PYTHON = "npm", "python"
MOST = 20
KEYS = {"name", "for", "from", "dev", "folder"}
_NPM = re.compile(r"(?:@[a-z0-9][a-z0-9._-]{0,60}/)?[a-z0-9][a-z0-9._-]{0,80}(?:@[~^]?\d[\w.+-]{0,40})?\Z")
_PY = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]{0,80}[A-Za-z0-9])?(?:\[[a-z0-9,_-]{1,60}\])?(?:(?:==|>=|~=)\d[\w.+]{0,30})?\Z")
_FOLDER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,60}\Z")
PROGRAMS = ("pytest", "ruff")  # Python packages that are themselves one of the first two checks


@dataclass(frozen=True)
class Package:
    name: str  # with a version, if the plan names one
    what: str
    source: str
    dev: bool = True
    folder: str = ""  # for npm: where package.json is; "" is the top

    @property
    def bare(self) -> str:
        if self.source == NPM:
            return self.name[0] + self.name[1:].split("@", 1)[0]
        return re.split(r"[\[=>~]", self.name, maxsplit=1)[0].lower().replace("_", "-")


@dataclass(frozen=True)
class Needs:
    packages: tuple[Package, ...] = ()
    checks: tuple[dict[str, Any], ...] = ()  # each a ``[[check]]`` table

    def __bool__(self) -> bool:
        return bool(self.packages or self.checks)

    @property
    def programs(self) -> tuple[str, ...]:
        """What daedalus.toml has to allow for them."""
        ran = [str(c.get("run") or "").split(maxsplit=1)[0] for c in self.checks if str(c.get("run") or "").strip()]
        return tuple(dict.fromkeys([*(p.bare for p in self.packages if p.source == PYTHON and p.bare in PROGRAMS), *ran]))


def package_problem(name: Any, source: Any) -> str:
    """Why this can't be a package's name, or "". ★ Only a name on the package site: never an address, a path or an option."""
    if source not in (NPM, PYTHON):
        return f"from must be \"{NPM}\" or \"{PYTHON}\", not {source!r}"
    if not isinstance(name, str) or not (_NPM if source == NPM else _PY).fullmatch(name):
        return f"{name!r} isn't a package's name on {'npm' if source == NPM else 'PyPI'} (a version may follow it; an address or a path can't)"
    return ""


def of(fm: dict[str, Any]) -> Needs:
    """What a plan that was checked asks for."""
    found = [Package(p["name"], str(p.get("for") or ""), p["from"], p.get("dev", True) is not False, str(p.get("folder") or ""))
             for p in fm.get("packages") or [] if isinstance(p, dict) and not package_problem(p.get("name"), p.get("from"))]
    return Needs(tuple(found), tuple(dict(c) for c in fm.get("checks") or [] if isinstance(c, dict)))


def problems(fm: dict[str, Any], config: ProjectConfig | None) -> list[str]:
    """Everything wrong with ``packages`` and ``checks``, each naming its field."""
    out: list[str] = []
    listed = fm.get("packages", [])
    if not isinstance(listed, list) or len(listed) > MOST:
        return [f"packages: must be a list of at most {MOST} {{name, for, from}}, or left out"]
    seen: set[tuple[str, str]] = set()
    for n, p in enumerate(listed, 1):
        where = f"packages[{n}]"
        if not isinstance(p, dict) or set(p) - KEYS or not {"name", "for", "from"} <= set(p):
            out.append(f"{where}: must be {{name, for, from}}, and optionally dev (false if the finished program itself uses it) and folder")
            continue
        if why := package_problem(p["name"], p["from"]):
            out.append(f"{where}: {why}")
        elif (key := (p["from"], Package(p["name"], "", p["from"]).bare)) in seen:
            out.append(f"{where}: {p['name']} is there twice")
        else:
            seen.add(key)
        out += [f"{where}.for: {why}. Say what it's for as Mohamed would, e.g. \"A tool for testing the page\"" for why in plain.problems(p["for"], "line")]
        if not isinstance(p.get("dev", True), bool):
            out.append(f"{where}.dev: must be true or false")
        if "folder" in p and (p["from"] != NPM or not isinstance(p["folder"], str) or not _FOLDER.fullmatch(p["folder"]) or p["folder"].casefold() == "vault"):
            out.append(f"{where}.folder: only for npm, one folder's name, e.g. \"web\"; leave it out for the top of the project")
    given = fm.get("checks", [])
    if given and not out:
        needs = of(fm)
        try:
            mine = checks.parse(given, (*(config.allow if config else ()), *needs.programs), "checks")
        except checks.CheckError as e:
            return [*out, str(e)]
        have = {c.name for c in config.more} if config else set()
        out += [f"checks: the project has a check called {c.name!r} already" for c in mine if c.name in have and c not in config.more]
        out += [f"checks: {why}. Mohamed reads a check's name" for c in mine for why in plain.problems(c.name, "line")]
    elif not isinstance(given, list):
        out.append("checks: must be a list of {name, kind, run, covers?}, or left out")
    return out


def with_plan(config: ProjectConfig | None, needs: Needs) -> ProjectConfig | None:
    """The settings as they'll be once Daedalus wrote what the plan needs."""
    if not needs:
        return config
    from daedalus.sandbox.config import ProjectConfig

    config = config or ProjectConfig(())
    allow = tuple(dict.fromkeys([*config.allow, *needs.programs]))
    have = {c.name for c in config.more}
    try:
        more = checks.parse([c for c in needs.checks if c.get("name") not in have], allow)
    except checks.CheckError:  # said by ``problems``
        more = ()
    lint = config.lint or (("ruff", "check") if any(p.bare == "ruff" and p.source == PYTHON for p in needs.packages) else ())
    return replace(config, allow=allow, more=(*config.more, *more), lint=lint, has_python=config.has_python or any(p.source == PYTHON for p in needs.packages))


# What an agent may not write in them ----------------------------------------------------------------------------------------------------

DEPENDS = ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies", "bundleDependencies", "bundledDependencies", "overrides", "workspaces")


def not_theirs(rel: str, before: str | None, after: str | None) -> str:
    """★ Why an agent may not write this: a lock, daedalus's own settings, or what the page's package file depends on. "" if it may."""
    name = rel.rsplit("/", 1)[-1].casefold()
    if "node_modules" in rel.casefold().split("/"):
        return "node_modules holds the installed packages, which every copy shares and nobody writes"
    if name == "package-lock.json":
        return "package-lock.json is written by Daedalus, when Mohamed said yes to a package. Ask for one with need_package"
    if name != "package.json":
        return ""

    def depends(text: str | None) -> Any:
        try:
            data = json.loads(text) if text else {}
            return {k: data[k] for k in DEPENDS if data.get(k)}
        except (ValueError, AttributeError, TypeError):
            return None
    was, now = depends(before), depends(after)
    if now is None:
        return "package.json has to be valid JSON"
    if now != (was or {}):
        return "what package.json depends on is Mohamed's to decide. Ask for a package with need_package; its scripts and settings are yours to change"
    return ""


__all__ = ["NPM", "Needs", "PYTHON", "Package", "not_theirs", "of", "package_problem", "problems", "with_plan"]
