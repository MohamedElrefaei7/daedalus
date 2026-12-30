"""The path policy: eight rules that every read and write passes through.

Deny by default. Each area lists, per op, exactly where that op may act;
anything not listed is refused. Nothing here is written as "allow unless X".

Rules (the number is PolicyError.rule):
  1. Location: inside a registered vault, the active repo, or the worktree.
     The repo is read-only; its only write is WRITE_CODE in the worktree.
  2. Shared vault: READ; PROPOSE into inbox/; USER_ACTION into practices/, lessons/.
  3. Pulled vaults: READ only.
  4. Off limits for every op: any .obsidian or .git component (case-folded),
     and anything inside <worktree>/vault/.
  5. Active vault writes, per op (see ACTIVE_VAULT_ALLOW). Never AGENTS.md or templates/.
     ★ Never agents/ either (commit 18b): an agent that could change its own `owns` could write anywhere.
     CREATE_ROLE, Mohamed's "Add an agent", makes a new note there and changes none. SET_OWNS, his too (commit 22e),
     changes the ``owns`` of one that exists and nothing else in it.
     ★ "Your idea.md" is written by WRITE_IDEA alone, his own page action (commit 26c). Nothing an agent can call uses it.
     PROPOSE into decisions/, concepts/ or components/ only edits a note that exists (commit 16f), and
     only within core.scope's edit scope: never a decision's title, its ## Decision section, or a
     non-link frontmatter key.
  6. WRITE_CODE only in the worktree, never in your own checkout, and (commit 18b) only the files the
     session's `writes` names: a plan task's files, or what its role may write.
  7. Commands: argv[0] is a bare name on the project's allow list, and runs only
     as <venv>/bin/<name>; the host's PATH never matters.
  8. Secrets (commit 13): a Claude-facing read (a session with deny_secrets, as
     daedalus-mcp builds them) never reads a path whose basename or any segment
     below its area's root matches SECRET_PATTERNS, compared case-folded.
"""

from __future__ import annotations

import fnmatch
import os
import posixpath
import re
from dataclasses import dataclass
from enum import Enum
from functools import lru_cache
from pathlib import Path
from typing import Iterable, Mapping, Protocol

from .schema import IDEA
from .session import Area, Session


class Op(Enum):
    READ = "read"
    PROPOSE = "propose"
    CREATE_LOG = "create_log"
    WRITE_PLAN = "write_plan"
    USER_ACTION = "user_action"
    WRITE_CODE = "write_code"
    WRITE_NOTE = "write_note"  # an agent writes a working note without a click (commit 19c)
    UNDO_NOTE = "undo_note"  # Mohamed takes one back
    CREATE_ROLE = "create_role"  # Mohamed adds an agent (commit 18b); no agent and no proposal has it
    WRITE_IDEA = "write_idea"  # Mohamed changes his own idea, on the page (commit 26c); no agent, no proposal and no Claude has it
    SET_OWNS = "set_owns"  # Mohamed changes which files an agent may write, on the checkup (commit 22e); no one else has it


class PolicyError(Exception):
    def __init__(self, rule: int, path: str | os.PathLike[str], reason: str) -> None:
        self.rule = rule
        self.path = os.fspath(path)
        self.reason = reason
        super().__init__(f"rule {rule}: {reason}: {self.path}")


@dataclass(frozen=True)
class Authorized:
    path: Path  # the resolved real path
    area: Area
    vault: str | None  # vault name for vault areas, else None
    rel: str  # path relative to the area's root, "/"-separated; "" for the root itself


# Allow tables. ANYWHERE means the whole area. Otherwise an entry ending in "/"
# allows anything inside that folder, and any other entry allows that exact
# root-level file. An op missing from a table is refused.
ANYWHERE = ("",)

ACTIVE_VAULT_ALLOW: Mapping[Op, tuple[str, ...]] = {
    Op.READ: ANYWHERE,
    Op.PROPOSE: ("inbox/", "questions/", "CONTEXT.md", "decisions/", "concepts/", "components/"),
    Op.CREATE_LOG: ("logs/",),
    Op.WRITE_PLAN: ("plans/",),
    Op.USER_ACTION: (
        "goals/", "sources/", "decisions/", "components/", "experiments/", "concepts/", "questions/", "CONTEXT.md",
    ),
    # ★ Commit 19c: the only places an agent writes with no click. Never what Mohamed decides or accepts.
    Op.WRITE_NOTE: ("concepts/", "components/", "logs/"),
    Op.UNDO_NOTE: ("concepts/", "components/", "logs/"),
    Op.WRITE_IDEA: (IDEA,),  # ★ this one file, and no other op may write it
    Op.CREATE_ROLE: ("agents/",),
    Op.SET_OWNS: ("agents/",),
}
SHARED_ALLOW: Mapping[Op, tuple[str, ...]] = {
    Op.READ: ANYWHERE,
    Op.PROPOSE: ("inbox/",),
    Op.USER_ACTION: ("practices/", "lessons/"),
}
PULLED_ALLOW: Mapping[Op, tuple[str, ...]] = {Op.READ: ANYWHERE}
REPO_ALLOW: Mapping[Op, tuple[str, ...]] = {Op.READ: ANYWHERE}
WORKTREE_ALLOW: Mapping[Op, tuple[str, ...]] = {Op.READ: ANYWHERE, Op.WRITE_CODE: ANYWHERE}

# ★ Rule 5 (commit 16f): PROPOSE here only edits a note that already exists, within core.scope's limits.
# New notes are drafted in inbox/; plans/, logs/ and the root files other than CONTEXT.md take no proposal.
PROPOSE_EDIT_ONLY = ("decisions/", "concepts/", "components/")

# Human-only paths in a vault: no op writes them, whatever the tables say.
HUMAN_ONLY = ("AGENTS.md", "templates/", "agents/")

# Path components that are off limits everywhere (rule 4), compared case-folded:
# macOS file systems ignore case, so .OBSIDIAN/app.json *is* .obsidian/app.json.
OFF_LIMITS = frozenset({".obsidian", ".git"})

# Rule 8: names Claude never reads, matched case-folded against the basename and every segment of the path
# below its area's root (the repo's or vault's own location never matters).
SECRET_PATTERNS = (".env", ".env.*", "*.pem", "*.key", "id_rsa*", "id_ed25519*", "*credentials*", "*secret*",
                   ".netrc", ".npmrc", ".pypirc")


def secret_match(rel: str) -> tuple[str, str] | None:
    """(segment, pattern) for the first segment of ``rel`` on the deny list, else None."""
    for part in str(rel).replace(os.sep, "/").split("/"):
        folded = part.casefold()
        for pattern in SECRET_PATTERNS:
            if folded and fnmatch.fnmatchcase(folded, pattern):
                return part, pattern
    return None


def secret_refusal(path: str, hit: tuple[str, str]) -> "PolicyError":
    return PolicyError(8, path, f"'{hit[0]}' matches the secrets deny list ({hit[1]}), so Claude never reads it")


def hidden(session: Session, rel: str) -> bool:
    """True if ``rel`` is on the deny list and the session is Claude-facing: listing tools leave it out."""
    return session.deny_secrets and secret_match(rel) is not None


def authorize(path: str | os.PathLike[str], op: Op, session: Session) -> Authorized:
    """Resolve ``path`` and check ``op`` against the eight rules, or raise PolicyError."""
    if not isinstance(op, Op):
        raise TypeError(f"op must be an Op, got {op!r}")
    raw = os.fspath(path)
    if not os.path.isabs(raw):
        raise PolicyError(1, raw, "path must be absolute")
    _check_off_limits(raw)
    try:
        # realpath follows every symlink, including a dangling final one, and
        # keeps any not-yet-existing tail as-is: a new file resolves to its
        # resolved parent plus its name.
        real = os.path.realpath(raw)
    except (OSError, ValueError) as e:
        raise PolicyError(1, raw, f"path can't be resolved ({e})") from None
    _check_off_limits(real)

    area, vault, rel = classify(real, session)
    if area is Area.OUTSIDE:
        raise PolicyError(1, real, "outside every registered vault, the active repo, and the worktree")
    if area is Area.WORKTREE and rel.split("/", 1)[0].casefold() == "vault":
        raise PolicyError(4, real, "the worktree's vault/ is off limits; vault notes go through the active vault")
    if area is Area.WORKTREE and op is Op.WRITE_CODE and session.writes is not None \
            and not path_matches(rel, session.writes):
        may = ", ".join(session.writes) or "none"
        raise PolicyError(6, real, f"{rel} isn't yours to change here; the files you may change: {may}")

    if op is Op.WRITE_NOTE and session.notes is not None and rel not in session.notes:
        raise PolicyError(5, real, f"a fix changes only the notes with the errors it was given: {', '.join(session.notes) or 'none'}")
    if op is Op.WRITE_NOTE and session.deny_secrets:  # ★ Claude proposes; it never writes
        raise PolicyError(5, real, "Claude writes no notes: draft it with propose_note, and Mohamed approves it")
    if op is Op.WRITE_IDEA and (session.deny_secrets or session.writes is not None):  # ★ an agent at work, or Claude
        raise PolicyError(5, real, "the idea is Mohamed's: only he changes it")
    if op is Op.READ and session.deny_secrets:
        hit = secret_match(rel) or secret_match(os.path.basename(raw))  # a symlink named .env counts too
        if hit is not None:
            raise secret_refusal(real, hit)
    _check_area(area, op, rel, raw, real)
    return Authorized(path=Path(real), area=area, vault=vault, rel=rel)


def classify(real: str, session: Session) -> tuple[Area, str | None, str]:
    """Return (area, vault name, rel path) for an already-resolved path."""
    for root, area, vault in session.areas:
        if real == root:
            return area, vault, ""
        if real.startswith(root + os.sep):
            return area, vault, real[len(root) + 1 :].replace(os.sep, "/")
    return Area.OUTSIDE, None, ""


def _check_off_limits(path: str) -> None:
    for part in path.split(os.sep):
        if part.casefold() in OFF_LIMITS:
            raise PolicyError(4, path, f"'{part}' paths are off limits")


def path_matches(path: str, patterns: Iterable[str]) -> bool:
    """True if a checkout-relative path is one of ``patterns``: ``**`` is any depth, ``*`` and ``?`` stay inside one
    name, a trailing ``/`` is everything below, and case doesn't count, as on macOS."""
    norm = posixpath.normpath(path)
    return any(_pattern(p).fullmatch(norm) for p in patterns)


@lru_cache(maxsize=512)
def _pattern(pattern: str) -> re.Pattern[str]:
    out = ""
    for part in re.split(r"(\*\*/|\*\*|\*|\?)", pattern + "**" if pattern.endswith("/") else pattern):
        out += {"**/": "(?:.+/)?", "**": ".+", "*": "[^/]*", "?": "[^/]"}.get(part, re.escape(part))
    return re.compile(out, re.IGNORECASE)


def _matches(rel: str, targets: Iterable[str]) -> bool:
    for target in targets:
        if target == "":
            return True
        if target.endswith("/"):
            if rel.startswith(target) and len(rel) > len(target):
                return True
        elif rel == target:
            return True
    return False


def _allow(rule: int, op: Op, rel: str, real: str, table: Mapping[Op, tuple[str, ...]], where: str) -> None:
    targets = table.get(op)
    if targets is None:
        raise PolicyError(rule, real, f"{op.name} is not allowed in {where}")
    if not _matches(rel, targets):
        allowed = ", ".join(targets)
        raise PolicyError(rule, real, f"{op.name} in {where} is allowed only in: {allowed}")


def _check_area(area: Area, op: Op, rel: str, raw: str, real: str) -> None:
    if area is Area.SHARED_VAULT:
        return _allow(2, op, rel, real, SHARED_ALLOW, "the shared vault")
    if area is Area.PULLED_VAULT:
        return _allow(3, op, rel, real, PULLED_ALLOW, "a pulled vault")
    if area is Area.ACTIVE_VAULT:
        if op is Op.WRITE_CODE:
            raise PolicyError(6, real, "WRITE_CODE is allowed only in the worktree")
        if op not in (Op.READ, Op.CREATE_ROLE, Op.SET_OWNS) and _matches(rel.casefold(), [p.casefold() for p in HUMAN_ONLY]):
            raise PolicyError(5, real, "roles are Mohamed's: he writes the notes in agents/ himself, in Obsidian"
                              if rel.casefold().startswith("agents/") else "AGENTS.md and templates/ are human-only")
        _allow(5, op, rel, real, ACTIVE_VAULT_ALLOW, "the active vault")
        if (op is Op.CREATE_LOG or op is Op.WRITE_NOTE and rel.startswith("logs/")) and (os.path.lexists(raw) or os.path.lexists(real)):
            raise PolicyError(5, real, "logs are create-only, and this log already exists")
        if op is Op.CREATE_ROLE and (os.path.lexists(raw) or os.path.lexists(real)):
            raise PolicyError(5, real, "this agent already has a note; change it in Obsidian")
        if op is Op.SET_OWNS and not os.path.isfile(real):
            raise PolicyError(5, real, "there's no such agent to change")
        if op is Op.PROPOSE and _matches(rel, PROPOSE_EDIT_ONLY) and not os.path.isfile(real):
            raise PolicyError(5, real, "a proposal may edit an existing note in decisions/, concepts/ or components/, "
                                       "but not create one there; draft a new note in inbox/")
        return None
    if area is Area.ACTIVE_REPO:
        if op is Op.WRITE_CODE:
            raise PolicyError(6, real, "WRITE_CODE is never allowed in your own checkout; use the worktree")
        return _allow(1, op, rel, real, REPO_ALLOW, "the active repo, which is read-only")
    if area is Area.WORKTREE:
        return _allow(1, op, rel, real, WORKTREE_ALLOW, "the worktree, which takes only code")
    # Deny by default: an area with no branch above allows nothing.
    raise PolicyError(1, real, f"no rule allows {op.name} in {area.value}")


class CommandConfig(Protocol):
    """What rule 7 needs from a project's daedalus.toml (daedalus.sandbox.config.ProjectConfig)."""

    @property
    def allow(self) -> Iterable[str]: ...


def check_argv(argv: object, config: CommandConfig) -> str:
    """Rule 7's checks that need no venv: the argv's shape, and the program's name. Returns the name."""
    if isinstance(argv, (str, bytes)) or not isinstance(argv, (list, tuple)):
        raise PolicyError(7, "", "a command must be an argv list, never a string for a shell")
    if not argv:
        raise PolicyError(7, "", "a command must be a non-empty argv list")
    for i, arg in enumerate(argv):
        if not isinstance(arg, str):
            raise PolicyError(7, repr(arg), f"argv[{i}] is a {type(arg).__name__}, not a string")
        if "\0" in arg:
            raise PolicyError(7, arg.replace("\0", "\\0"), f"argv[{i}] contains a NUL byte")
    name = argv[0]
    allow = sorted(set(config.allow))
    if not name:
        raise PolicyError(7, "", "argv[0] must name a program")
    if "/" in name or (os.altsep is not None and os.altsep in name):
        raise PolicyError(7, name, "argv[0] must be a bare program name, not a path; allowed programs run "
                                   f"only from the project venv ({', '.join(allow) or 'none allowed'})")
    if name not in allow:
        raise PolicyError(7, name, f"program {name!r} isn't in this project's daedalus.toml allow list "
                                   f"({', '.join(allow) or 'empty'})")
    return name


def check_role_program(argv: object, can_run: tuple[str, ...] | None) -> None:
    """Rule 7, for an agent at work (commit 18b): only the programs its role may run. ``None``: no role is acting."""
    if can_run is not None and isinstance(argv, (list, tuple)) and argv and argv[0] not in can_run:
        raise PolicyError(7, str(argv[0]), f"your role can't run {argv[0]!r}; it can run {', '.join(can_run) or 'nothing'}")


def authorize_command(argv: object, config: CommandConfig, venv: str | os.PathLike[str] | None, found: Path | None = None) -> Path:
    """Rule 7: ``argv`` may run only as the pinned program ``<venv>/bin/<argv[0]>``, which is returned.

    The name must be bare and allowed. It resolves only inside the venv, so the
    host's PATH never matters and /tmp/evil/pytest is unreachable. The path is
    returned unresolved: a venv's bin/python is a symlink, and Python finds its
    venv from the path it was started as.

    ``venv`` None (commit 26a): the program is ``found``, which the sandbox looked up in the page's own packages, or the installed Node.
    """
    name = check_argv(argv, config)
    if venv is None:
        if found is None or not os.access(found, os.X_OK):
            raise PolicyError(7, name, f"{name!r} is allowed but isn't installed among the page's packages; add it to package.json and its lock")
        return Path(found)
    pinned = Path(venv) / "bin" / name
    if not (pinned.is_file() and os.access(pinned, os.X_OK)):
        raise PolicyError(7, pinned, f"{name!r} is allowed but isn't installed in the project venv ({venv}); "
                                     "add it to the project's dependencies and uv.lock")
    return pinned
