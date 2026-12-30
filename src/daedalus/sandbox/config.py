"""daedalus.toml: the project's committed sandbox settings, read from your own checkout.

    [sandbox]
    allow = ["pytest", "ruff"]   # programs agents may run
    timeout_s = 300
    allow_localhost = false      # true only if tests need to bind local sockets
    lint = "ruff check"          # optional (commit 21): the project's linter; daedalus says which files

    [[check]]                    # optional (commit 26a): tests or lint that aren't Python's; see core.checks
    name = "The page's tests"
    kind = "test"
    run = "vitest run"

    [context]                    # optional (commit 13): what Claude reads in its own app
    exploration_budget = 40000   # outside reads past this many characters in a window start with a warning

    [agents]                     # optional
    max_agents = 3               # tasks of a plan that run at once
    orchestrator_budget = 0.25   # dollars the orchestrator may spend on its own turns in one plan run
    version_control_budget = 0.10  # dollars version control may spend a day
    daily_cap = 1.00             # dollars a day while you work in this project, instead of config.toml's

It's read from the project repo root (your checkout), never from a worktree,
so code an agent edits can't widen what it may run. No file means the project
can't run commands. Unknown keys are errors, like config.toml's.
"""

from __future__ import annotations

import os
import shlex
import tomllib
from dataclasses import dataclass
from pathlib import Path

from daedalus.core import checks, codelint

from .errors import SandboxConfigError

FILENAME = "daedalus.toml"
MAX_TIMEOUT_S = 3600
EXAMPLE = '[sandbox]\nallow = ["pytest", "ruff"]   # programs agents may run\ntimeout_s = 300\nallow_localhost = false\n'


@dataclass(frozen=True)
class ProjectConfig:
    allow: tuple[str, ...]
    timeout_s: int = 300
    allow_localhost: bool = False
    lint: tuple[str, ...] = ()  # the project's Python linter; (): only notes are checked, unless ``checks`` has another
    more: tuple[checks.Check, ...] = ()  # commit 26a: every [[check]]
    has_python: bool = True  # ★ False only for a project with nothing in Python yet: then pytest has nothing to look at, and nothing is wrong

    @property
    def checks(self) -> tuple[checks.Check, ...]:
        """Python's two first, then the project's own."""
        return (*(checks.python(self.allow, self.lint) if self.has_python else ()), *self.more)

    @property
    def tests(self) -> tuple[checks.Check, ...]:
        return tuple(c for c in self.checks if c.kind == checks.TEST)

    @property
    def linters(self) -> tuple[checks.Check, ...]:
        return tuple(c for c in self.checks if c.kind == checks.LINT)


def load_config(repo: str | os.PathLike[str]) -> ProjectConfig:
    path = Path(repo) / FILENAME
    try:
        with open(path, "rb") as f:
            data = tomllib.load(f)
    except FileNotFoundError:
        raise SandboxConfigError(
            f"{path} doesn't exist, so this project can't run commands. To allow some, commit a "
            f"{FILENAME} at the repo root:\n\n{EXAMPLE}") from None
    except tomllib.TOMLDecodeError as e:
        raise SandboxConfigError(f"{path}: not valid TOML: {e}") from None
    return parse(data, path)


@dataclass(frozen=True)
class ContextConfig:
    context_soft_cap: int = 60_000  # unused since commit 23f, and still accepted: a project's file may have it
    exploration_budget: int = 40_000


CONTEXT_KEYS = ("context_soft_cap", "exploration_budget")


def parse_context(data: dict, where: object = FILENAME) -> ContextConfig:
    ctx = data.get("context", {})
    if not isinstance(ctx, dict):
        raise SandboxConfigError(f"{where}: [context] must be a table")
    extra = sorted(set(ctx) - set(CONTEXT_KEYS))
    if extra:
        raise SandboxConfigError(f"{where}: unknown key {', '.join(extra)} in [context] "
                                 f"(the keys are {', '.join(CONTEXT_KEYS)})")
    values = {}
    for key in CONTEXT_KEYS:
        if key in ctx:
            v = ctx[key]
            if isinstance(v, bool) or not isinstance(v, int) or v < 1:
                raise SandboxConfigError(f"{where}: context.{key} must be a whole number of characters, at least 1")
            values[key] = v
    return ContextConfig(**values)


def load_context_config(repo: str | os.PathLike[str]) -> ContextConfig:
    """daedalus.toml's [context] table from your checkout; the defaults if there's no file or no table."""
    path = Path(repo) / FILENAME
    try:
        with open(path, "rb") as f:
            data = tomllib.load(f)
    except FileNotFoundError:
        return ContextConfig()
    except tomllib.TOMLDecodeError as e:
        raise SandboxConfigError(f"{path}: not valid TOML: {e}") from None
    return parse_context(data, path)


MAX_AGENTS = 3  # how many tasks of a plan run at once, unless daedalus.toml says
MOST_AGENTS = 8
ORCHESTRATOR_BUDGET = 0.25  # USD the orchestrator may spend on its own turns in one plan run
VERSION_CONTROL_BUDGET = 0.10  # USD version control may spend on its own words in a day (commit 25a)
AGENTS_KEYS = ("max_agents", "orchestrator_budget", "version_control_budget", "daily_cap")


@dataclass(frozen=True)
class AgentsConfig:
    max_agents: int = MAX_AGENTS
    orchestrator_budget: float = ORCHESTRATOR_BUDGET
    version_control_budget: float = VERSION_CONTROL_BUDGET
    daily_cap: float | None = None  # None: the one in ~/.config/daedalus/config.toml


def _dollars(table: dict, key: str, default: float | None, where: object) -> float | None:
    usd = table.get(key, default)
    if usd is None:
        return None
    if isinstance(usd, bool) or not isinstance(usd, (int, float)) or not 0 <= usd < float("inf"):
        raise SandboxConfigError(f"{where}: agents.{key} must be an amount in dollars, 0 or more")
    return float(usd)


def parse_agents(data: dict, where: object = FILENAME) -> AgentsConfig:
    """[agents]: max_agents (commit 18c), orchestrator_budget (commit 19b) and daily_cap (commit 22.0)."""
    table = data.get("agents", {})
    if not isinstance(table, dict):
        raise SandboxConfigError(f"{where}: [agents] must be a table")
    extra = sorted(set(table) - set(AGENTS_KEYS))
    if extra:
        raise SandboxConfigError(f"{where}: unknown key {', '.join(extra)} in [agents] "
                                 f"(the keys are {', '.join(AGENTS_KEYS)})")
    n = table.get("max_agents", MAX_AGENTS)
    if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= MOST_AGENTS:
        raise SandboxConfigError(f"{where}: agents.max_agents must be a whole number from 1 to {MOST_AGENTS}")
    return AgentsConfig(n, _dollars(table, "orchestrator_budget", ORCHESTRATOR_BUDGET, where),
                        _dollars(table, "version_control_budget", VERSION_CONTROL_BUDGET, where),
                        _dollars(table, "daily_cap", None, where))


def agents_config(repo: str | os.PathLike[str]) -> AgentsConfig:
    """[agents] from your checkout's daedalus.toml."""
    try:
        with open(Path(repo) / FILENAME, "rb") as f:
            return parse_agents(tomllib.load(f), Path(repo) / FILENAME)
    except FileNotFoundError:
        return AgentsConfig()
    except tomllib.TOMLDecodeError as e:
        raise SandboxConfigError(f"{Path(repo) / FILENAME}: not valid TOML: {e}") from None


def max_agents(repo: str | os.PathLike[str]) -> int:
    return agents_config(repo).max_agents


def orchestrator_budget(repo: str | os.PathLike[str]) -> float:
    return agents_config(repo).orchestrator_budget


def version_control_budget(repo: str | os.PathLike[str]) -> float:
    return agents_config(repo).version_control_budget


def parse(data: dict, where: object = FILENAME) -> ProjectConfig:
    extra = sorted(set(data) - {"sandbox", "context", "agents", "check"})
    if extra == ["daily_cap"]:
        raise SandboxConfigError(f"{where}: daily_cap goes under [agents]")
    if extra:
        raise SandboxConfigError(f"{where}: unknown table or key {', '.join(extra)}; only [sandbox], [context], "
                                 "[agents] and [[check]] are allowed")
    parse_context(data, where)
    parse_agents(data, where)
    sb = data.get("sandbox")
    if not isinstance(sb, dict):
        raise SandboxConfigError(f"{where}: needs a [sandbox] table")
    extra = sorted(set(sb) - {"allow", "timeout_s", "allow_localhost", "lint"})
    if extra:
        raise SandboxConfigError(f"{where}: unknown key {', '.join(extra)} in [sandbox] "
                                 "(the keys are allow, timeout_s, allow_localhost, lint)")
    allow = sb.get("allow")
    if not isinstance(allow, list) or not all(isinstance(a, str) for a in allow):
        raise SandboxConfigError(f"{where}: sandbox.allow must be a list of program names")
    for name in allow:
        if not name or "/" in name or "\0" in name or name in (".", ".."):
            raise SandboxConfigError(f"{where}: sandbox.allow entry {name!r} must be a bare program name, "
                                     "with no '/'; it's looked up only in the project venv's bin/")
    timeout = sb.get("timeout_s", 300)
    if isinstance(timeout, bool) or not isinstance(timeout, int) or not 1 <= timeout <= MAX_TIMEOUT_S:
        raise SandboxConfigError(f"{where}: sandbox.timeout_s must be a whole number of seconds, 1 to {MAX_TIMEOUT_S}")
    localhost = sb.get("allow_localhost", False)
    if not isinstance(localhost, bool):
        raise SandboxConfigError(f"{where}: sandbox.allow_localhost must be true or false")
    lint = _lint(sb.get("lint"), allow, where)
    try:
        more = checks.parse(data.get("check", []), allow, where)
    except checks.CheckError as e:
        raise SandboxConfigError(str(e)) from None
    return ProjectConfig(tuple(dict.fromkeys(allow)), timeout, localhost, lint, more)


def _lint(value: object, allow: list[str], where: object) -> tuple[str, ...]:
    if value is None:
        return ()
    try:
        argv = shlex.split(value) if isinstance(value, str) else []
    except ValueError:
        argv = []
    if (why := codelint.check_command(argv, codelint.PYTHON)) is not None:
        raise SandboxConfigError(f"{where}: sandbox.lint {why}, e.g. lint = \"ruff check\"")
    if argv[0] not in allow:
        raise SandboxConfigError(f"{where}: sandbox.lint runs {argv[0]}, which sandbox.allow doesn't list")
    return tuple(argv)
