"""The project's own code linter (commit 21a): which ones daedalus knows, how it reads what they say, and every way there
is to make one stop complaining without fixing anything.

★ Pure: nothing here runs a command. ``terminal.linting`` runs the linter, sandboxed, and compares with the task's start.

daedalus.toml names the linter, ``lint = "ruff check"``, and a ``[[check]]`` the one for a web page (commit 26a: ESLint). Any suppression or setting in the tables below counts, whichever
linter the project uses: they share the same comments, and a project may run a second one elsewhere.
"""

from __future__ import annotations

import configparser
import json
import os
import posixpath
import re
import tomllib
from collections import Counter
from dataclasses import dataclass
from typing import Any, Iterable

# What a linter found ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Found:
    path: str
    line: int | None
    code: str
    message: str
    error: bool = True

    @property
    def text(self) -> str:
        return f"{self.path}{f':{self.line}' if self.line else ''}: {self.code + ' ' if self.code else ''}{self.message}"

    @property
    def key(self) -> tuple[str, str, str]:
        """The same finding before and after an edit: its line may have moved, and so may any number in its message."""
        return self.path, self.code, re.sub(r"\d+", "N", self.message)


@dataclass(frozen=True)
class Linter:
    extra: tuple[str, ...]  # added after the command daedalus.toml gives: a readable format, no cache, nothing fixed
    line: re.Pattern[str]
    subcommand: str | None = None  # the only one that lints (`ruff check`)
    broken: tuple[int, ...] = ()  # exit codes that mean it didn't lint
    suffixes: tuple[str, ...] = (".py", ".pyi")


_CODED = re.compile(r"^(?P<path>[^:\n]+):(?P<line>\d+):(?:\d+:)? (?P<code>[A-Za-z][\w-]*):? (?:\[\*\] )?(?P<message>.+)$", re.M)
_MYPY = re.compile(r"^(?P<path>[^:\n]+):(?P<line>\d+):(?:\d+:)? (?P<level>error|warning): (?P<message>.+?)(?:  \[(?P<code>[\w-]+)\])?$", re.M)
LINTERS = {
    "ruff": Linter(("--no-cache", "--no-fix", "--force-exclude", "--output-format=concise"), _CODED, "check", (2,)),
    "flake8": Linter((), _CODED),
    "pylint": Linter(("--score=n", "--reports=n", "--persistent=n", "--output-format=text"), _CODED, None, (32,)),
    "mypy": Linter(("--no-error-summary", "--no-pretty", "--show-error-codes", "--cache-dir=/dev/null"), _MYPY),
    # Its answer is JSON: no one-line format comes with it any more.
    "eslint": Linter(("--format=json", "--no-warn-ignored"), re.compile(r"(?!)"), None, (2,), (".js", ".mjs", ".cjs", ".jsx", ".ts", ".mts", ".cts", ".tsx")),
}
PYTHON = ("ruff", "flake8", "pylint", "mypy")  # what [sandbox] lint may be; any other is a [[check]]
SUFFIXES = tuple(dict.fromkeys(s for x in LINTERS.values() for s in x.suffixes))


def suffixes(program: str) -> tuple[str, ...]:
    return LINTERS[program].suffixes


def check_command(argv: list[str], known: Iterable[str] = tuple(LINTERS)) -> str | None:
    """Why ``argv`` can't be a project's linter, or None."""
    if not argv or argv[0] not in known:
        return f"must start with a linter daedalus can read: {', '.join(known)}"
    want = LINTERS[argv[0]].subcommand
    if want and argv[1:2] != [want]:
        return f"must start with `{argv[0]} {want}`"
    return None


def command(argv: Iterable[str], files: Iterable[str]) -> list[str]:
    words = [w for w in argv if w != "."]  # daedalus says which files
    return [*words, *LINTERS[words[0]].extra, *files]


def parse(program: str, output: str, root: str = "") -> list[Found]:
    out = []
    if program == "eslint":
        return _eslint(output, root)
    for m in LINTERS[program].line.finditer(output):
        g = m.groupdict()
        path = g["path"]
        if root and path.startswith(root.rstrip("/") + "/"):
            path = path[len(root.rstrip("/")) + 1:]
        code = g.get("code") or ""
        warning = g.get("level") == "warning" or (program == "pylint" and code[:1] in "CRWI")
        out.append(Found(posixpath.normpath(path), int(g["line"]), code, g["message"].strip(), not warning))
    return out


def _eslint(output: str, root: str) -> list[Found]:
    try:
        files = json.loads(output)
        return [Found(posixpath.normpath(os.path.relpath(f["filePath"], root) if root and os.path.isabs(f["filePath"]) else f["filePath"]), m.get("line"),
                      m.get("ruleId") or "", " ".join(str(m["message"]).split()), m.get("severity") == 2) for f in files for m in f["messages"]]
    except (ValueError, KeyError, TypeError, AttributeError):
        return []


def couldnt_run(program: str, exit_code: int, timed_out: bool, found: list[Found]) -> bool:
    """A linter that failed and named nothing didn't lint."""
    return timed_out or exit_code in LINTERS[program].broken or (exit_code != 0 and not found)


def added(now: list[Found], before: list[Found], renamed: dict[str, str], touched: dict[str, set[int]]) -> list[Found]:
    """★ What ``now`` has more of than ``before``. ``renamed``: a file's old name by its new one. Of several alike, the ones
    on lines that changed (``touched``) are named first, since they are the likelier new ones."""
    had = Counter(f.key for f in before)
    groups: dict[tuple, list[Found]] = {}
    for f in now:
        groups.setdefault((renamed.get(f.path, f.path), *f.key[1:]), []).append(f)
    out = []
    for key, fs in groups.items():
        fs.sort(key=lambda f: (f.line not in touched.get(f.path, set()), f.line or 0))
        out += fs[:max(0, len(fs) - had[key])]
    return sorted(out, key=lambda f: (f.path, f.line or 0, f.code))


# ★ Silencing it ------------------------------------------------------------------------------------------
#
# One table, by linter: the comments that make it skip a line, a block or a file, and the files and tables that hold its
# settings. An agent that adds or changes any of these hasn't fixed anything, so each counts as a new error, unless its
# task asks for that very one.

SUPPRESSIONS: dict[str, tuple[str, ...]] = {
    "ruff": (r"ruff\s*:\s*[^#\n]*", r"noqa\b(?:\s*:\s*[A-Z]+\d+(?:[,\s]+[A-Z]+\d+)*)?"),
    "flake8": (r"flake8\s*[:=]\s*[^#\n]*",),
    "pylint": (r"pylint\s*:\s*[^#\n]*",),
    "mypy": (r"type\s*:\s*ignore(?:\[[^\]\n]*\])?", r"mypy\s*:\s*[^#\n]*"),
    "pyright": (r"pyright\s*:\s*[^#\n]*",),
    "isort": (r"isort\s*:\s*[^#\n]*",),
}
# The same for a web page's files, whose comments look different (commit 26a).
WEB_SUPPRESSIONS: dict[str, tuple[str, ...]] = {
    "eslint": (r"eslint-disable(?:-next-line|-line)?\b[^*\n]*", r"eslint\s+[\w@/-]+\s*:[^*\n]*"),
    "typescript": (r"@ts-(?:ignore|nocheck|expect-error)\b",),
}
NO_TYPE_CHECK = r"@(?:\w+\.)?no_type_check\b"  # mypy's and pyright's, the one that isn't a comment
SETTINGS_FILES: dict[str, tuple[str, ...]] = {
    "ruff": ("ruff.toml", ".ruff.toml"), "flake8": (".flake8",),
    "pylint": ("pylintrc", ".pylintrc", "pylintrc.toml", ".pylintrc.toml"),
    "mypy": ("mypy.ini", ".mypy.ini"), "pyright": ("pyrightconfig.json",), "isort": (".isort.cfg",),
}
WEB_SETTINGS_FILES: dict[str, tuple[str, ...]] = {
    "eslint": (*(f"eslint.config.{x}" for x in ("js", "mjs", "cjs", "ts", "mts", "cts")), ".eslintrc", ".eslintignore",
               *(f".eslintrc.{x}" for x in ("js", "cjs", "json", "yml", "yaml"))),
}
SHARED_JSON = ("package.json",)  # "eslintConfig"
SHARED_TOML = ("pyproject.toml",)  # [tool.<linter>]
SHARED_INI = ("setup.cfg", "tox.ini")  # [<linter>], [<linter>:…], [<linter>-…], [<linter>.…]
OURS = "daedalus.toml"  # [sandbox] lint names the linter itself

_SUPPRESSION = re.compile("|".join([rf"#\s*(?P<{name}>{'|'.join(ps)})" for name, ps in SUPPRESSIONS.items()]
                                   + [f"(?P<decorator>{NO_TYPE_CHECK})"]), re.I)


_WEB_SUPPRESSION = re.compile("|".join(rf"(?://|/\*)\s*(?P<{name}>{'|'.join(ps)})" for name, ps in WEB_SUPPRESSIONS.items()), re.I)


def _plain(text: str) -> str:
    """In one case, with single spaces, and the same spacing round every colon."""
    return re.sub(r"\s*:\s*", ": ", " ".join(text.lower().split())).strip()


def suppressions(line: str) -> list[str]:
    """Every suppression on one line of code, as written but for case and spacing."""
    return [_plain(m.group(0).lstrip("# ")) for m in _SUPPRESSION.finditer(line)] + \
        [f"// {_plain(m.group(0).lstrip('/* '))}" for m in _WEB_SUPPRESSION.finditer(line)]


def silenced(path: str, hunks: list["Hunk"], asks: str) -> list[Found]:
    """★ Suppressions these changes add to one file. One that was there may be moved with its line, or stay on a line that's
    edited in place; each covers one."""
    asked = _plain(asks)
    had = [(i, s, line.strip()) for i, h in enumerate(hunks) for _, line in h.removed for s in suppressions(line)]
    new = [(i, s, line.strip(), n) for i, h in enumerate(hunks) for n, line in h.added for s in suppressions(line)]
    for same in (lambda a, b: a[1:3] == b[1:3], lambda a, b: a[:2] == b[:2]):  # the same line, then the same place
        for a in list(new):
            b = next((b for b in had if same(a, b)), None)
            if b is not None:
                had.remove(b)
                new.remove(a)
    return [Found(path, n, "", f"`{s}` turns type checking off" if s.startswith("@") else
                  f"`{'' if s.startswith('//') else '# '}{s}` silences the linter instead of fixing what it says")
            for _, s, _, n in new if not re.search(rf"(?<![\w@]){re.escape(s)}(?![\w:\[])", asked)]


def is_settings_file(path: str) -> bool:
    name = posixpath.basename(path)
    return name in (*SHARED_TOML, *SHARED_INI, *SHARED_JSON, OURS) or any(name in fs for fs in (*SETTINGS_FILES.values(), *WEB_SETTINGS_FILES.values()))


def settings(path: str, text: str | None) -> dict[str, Any]:
    """Each linter's settings in one file, or {} (None: no such file). A file that doesn't parse is compared whole."""
    name = posixpath.basename(path)
    if text is None:
        return {}
    whole = {tool: text for tool, files in (*SETTINGS_FILES.items(), *WEB_SETTINGS_FILES.items()) if name in files}
    if whole:
        return whole
    try:
        if name == OURS:
            data = tomllib.loads(text)
            lint, more = (data.get("sandbox") or {}).get("lint"), [c for c in data.get("check") or [] if c.get("kind") == "lint"]
            return {**({"lint": lint} if lint is not None else {}), **({"lint checks": more} if more else {})}
        if name in SHARED_JSON:
            ours = json.loads(text).get("eslintConfig")
            return {"eslint": ours} if ours is not None else {}
        if name in SHARED_TOML:
            tools = tomllib.loads(text).get("tool") or {}
            return {t: tools[t] for t in SUPPRESSIONS if t in tools}
        if name in SHARED_INI:
            ini = configparser.RawConfigParser(strict=False)
            ini.read_string(text)
            return {s: dict(ini[s]) for s in ini.sections()
                    if any(re.match(rf"{t}(?:$|[:.\-])", s) for t in SUPPRESSIONS)}
    except (tomllib.TOMLDecodeError, configparser.Error, AttributeError, TypeError, ValueError):
        return {"unreadable": text}
    return {}


def loosened(path: str, before: str | None, now: str | None, asks: str, files: Iterable[str] | None) -> list[Found]:
    """★ Any change to a linter's settings, looser or not: nobody has to judge which. Allowed when the task names the linter
    and lists the file (a goal has no list)."""
    a, b = settings(path, before), settings(path, now)
    changed = [k for k in sorted({*a, *b}) if a.get(k) != b.get(k)]
    listed = files is None or path.casefold() in {f.casefold() for f in files}
    tool = lambda k: re.split(r"[:.\-]", k)[0]  # noqa: E731
    return [Found(path, None, "", f"changes {tool(k)}'s settings" if k not in ("unreadable", "lint", "lint checks") else
                  "can't be read any more, so its linter settings can't be compared" if k == "unreadable" else
                  "changes which linter this project uses")
            for k in changed if not (listed and re.search(rf"\b{re.escape(tool(k))}\b", asks, re.I))]


# What changed ---------------------------------------------------------------------------------------------

@dataclass
class Hunk:
    removed: list[tuple[int, str]]
    added: list[tuple[int, str]]


_HUNK = re.compile(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@")


def parse_diff(diff: str) -> list[Hunk]:
    """The hunks of one file's ``git diff -U0``."""
    out: list[Hunk] = []
    old = new = 0
    for line in diff.splitlines():
        if m := _HUNK.match(line):
            old, new = int(m[1]), int(m[2])
            out.append(Hunk([], []))
        elif out and line.startswith("-"):
            out[-1].removed.append((old, line[1:]))
            old += 1
        elif out and line.startswith("+"):
            out[-1].added.append((new, line[1:]))
            new += 1
    return out


def lintable(paths: Iterable[str]) -> list[str]:
    return sorted(p for p in paths if os.path.splitext(p)[1] in SUFFIXES)
