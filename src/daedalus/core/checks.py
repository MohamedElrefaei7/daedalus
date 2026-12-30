"""A project's checks (commit 26a): each has a plain name, whether it's tests or lint, its command, and which files it covers.

Python's pytest and its linter are the first two, taken from ``[sandbox]`` as before. Any other is a ``[[check]]`` in daedalus.toml:

    [[check]]
    name = "The page's tests"      # as Mohamed reads it
    kind = "test"                  # or "lint"
    run = "vitest run"             # daedalus adds the files, and asks for a report
    covers = ["web/**/*.ts"]       # optional for a tool it knows

★ A test check has to name its tests. JUnit XML is the one format, since Node's own runner, Vitest and pytest can all write it. A command
daedalus can't ask for one needs ``{report}`` where the report's file goes; without it, it can't be a test check, because "it fails first,
then it passes" couldn't be shown.

★ ``said`` puts a report in the one form everything here already reads (pytest's own: PASSED, FAILED and ERROR lines, the counts, its exit
codes), so every rule about tests is one rule. A test file that couldn't be loaded is an ERROR and never a FAILED test: it shows nothing
about what its tests would have said.

Pure: nothing here runs anything.
"""

from __future__ import annotations

import os
import posixpath
import re
import shlex
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from .policy import path_matches

TEST, LINT = "test", "lint"
PYTEST, JUNIT, LINTER = "pytest", "junit", "linter"  # how what it says is read
SCRIPTS = ("js", "mjs", "cjs", "jsx", "ts", "mts", "cts", "tsx")
_WEB_TEST = re.compile(rf"(?:^|/)[^/]+\.(?:test|spec)\.(?:{'|'.join(SCRIPTS)})$")
REPORT = "{report}"
# How each runner is asked for a report by name, and what it's sure to understand.
_ASKED = {"node": ("--test-reporter=junit", f"--test-reporter-destination={REPORT}"),
          "vitest": ("--reporter=junit", f"--outputFile={REPORT}")}
_KNOWN = {"node": ("js", "mjs", "cjs"), "vitest": SCRIPTS}
_FIRST = {"node": ("node", "--test"), "vitest": ("vitest", "run")}  # else the first watches for ever, or runs the file as a program
CANT_LOAD = 3  # an exit code no test runner uses for "a test failed"
MAX_SAID = 60_000  # characters of failures in what's said


class CheckError(ValueError):
    """A ``[[check]]`` that can't be one; the message says why, and what to write."""


@dataclass(frozen=True)
class Check:
    name: str
    kind: str
    argv: tuple[str, ...]
    covers: tuple[str, ...]
    reads: str = JUNIT

    def covers_file(self, path: str) -> bool:
        return path_matches(path, self.covers)


PYTHON_TESTS = Check("The Python tests", TEST, ("pytest", "-q"), ("**/*.py",), PYTEST)


def python(allow: Iterable[str], lint: tuple[str, ...]) -> tuple[Check, ...]:
    """The first two, from ``[sandbox]``."""
    return (*((PYTHON_TESTS,) if "pytest" in tuple(allow) else ()), *((Check("Lint", LINT, lint, _lints(lint[0]), LINTER),) if lint else ()))


def _lints(program: str) -> tuple[str, ...]:
    from .codelint import suffixes

    return tuple(f"**/*{s}" for s in suffixes(program))


def is_web_test(path: str) -> bool:
    return _WEB_TEST.search(path) is not None


def is_test_file(path: str) -> bool:
    name = posixpath.basename(path)
    return name == "conftest.py" or (name.endswith(".py") and (name.startswith("test_") or name.endswith("_test.py"))) or is_web_test(path)


def parse(tables: Any, allow: Iterable[str], where: object = "daedalus.toml") -> tuple[Check, ...]:
    """The ``[[check]]`` tables. Raises CheckError with what's wrong with the first bad one."""
    if not isinstance(tables, list) or not all(isinstance(t, dict) for t in tables):
        raise CheckError(f"{where}: each check is a [[check]] table")
    out: list[Check] = []
    for t in tables:
        name, kind, run, covers = t.get("name"), t.get("kind"), t.get("run"), t.get("covers")
        at = f"{where}: check {name!r}" if isinstance(name, str) else f"{where}: a check"
        if extra := sorted(set(t) - {"name", "kind", "run", "covers"}):
            raise CheckError(f"{at}: unknown key {', '.join(extra)} (the keys are name, kind, run, covers)")
        if not isinstance(name, str) or not name.strip() or "\n" in name or len(name) > 60:
            raise CheckError(f"{at} needs a name of one line, as Mohamed would say it, e.g. name = \"The page's tests\"")
        if name in {c.name for c in out}:
            raise CheckError(f"{at}: there are two of that name")
        if kind not in (TEST, LINT):
            raise CheckError(f"{at}: kind must be \"test\" or \"lint\"")
        try:
            argv = tuple(shlex.split(run)) if isinstance(run, str) else ()
        except ValueError:
            argv = ()
        if not argv or "/" in argv[0]:
            raise CheckError(f"{at}: run must be one command, e.g. run = \"vitest run\"")
        if argv[0] not in tuple(allow):
            raise CheckError(f"{at} runs {argv[0]}, which sandbox.allow doesn't list")
        if covers is not None and (not isinstance(covers, list) or not covers or not all(isinstance(c, str) and c.strip() for c in covers)):
            raise CheckError(f"{at}: covers must be a list of patterns, e.g. covers = [\"web/**/*.js\"]")
        out.append(_test(at, name, argv, covers) if kind == TEST else _lint(at, name, argv, covers))
    return tuple(out)


def _test(at: str, name: str, argv: tuple[str, ...], covers: list[str] | None) -> Check:
    if argv[0] == "pytest":
        raise CheckError(f"{at}: pytest is a check already, by being in sandbox.allow")
    if argv[0] in _FIRST and argv[:2] != _FIRST[argv[0]]:
        raise CheckError(f"{at}: run must start with `{' '.join(_FIRST[argv[0]])}`")
    if argv[0] not in _ASKED and not any(REPORT in a for a in argv):
        raise CheckError(f"{at}: daedalus doesn't know how to ask {argv[0]} which tests ran, so it can't be a test check: whether a test failed first "
                         f"couldn't be shown. Give it a JUnit XML report, with {REPORT} where the file goes")
    if covers is None and argv[0] not in _KNOWN:
        raise CheckError(f"{at}: covers must say which files it's about, e.g. covers = [\"web/**/*.js\"]")
    return Check(name, TEST, argv, tuple(covers) if covers else tuple(f"**/*.{s}" for s in _KNOWN[argv[0]]))


def _lint(at: str, name: str, argv: tuple[str, ...], covers: list[str] | None) -> Check:
    from .codelint import check_command

    if (why := check_command(list(argv))) is not None:
        raise CheckError(f"{at}: run {why}")
    return Check(name, LINT, argv, tuple(covers) if covers else _lints(argv[0]), LINTER)


# Which check a command is ------------------------------------------------------------------------------------------------------------

def of(argv: Iterable[str], checks: Iterable[Check]) -> Check | None:
    """The test check ``argv`` is, or a part of (some of its files, or named tests in them)."""
    argv = tuple(argv)
    for c in checks:
        if c.kind == TEST and argv and (argv[0] == "pytest" if c.reads == PYTEST else argv[:len(c.argv)] == c.argv):
            return c
    return None


def named(argv: Iterable[str], check: Check) -> list[str]:
    """The test files, or tests in them (``path::name``), a web check's command names."""
    return [a for a in tuple(argv)[len(check.argv):] if is_web_test(a.split("::", 1)[0])]


def running(tests: Iterable[str], checks: Iterable[Check]) -> list[str] | None:
    """The command that runs exactly these tests (``path`` or ``path::name``), or None if no one check runs them all."""
    tests, checks = list(tests), [c for c in checks if c.kind == TEST]
    for c in checks:
        if tests and all((t.split("::", 1)[0].endswith(".py")) == (c.reads == PYTEST) and c.covers_file(t.split("::", 1)[0]) for t in tests):
            return [*c.argv, *tests]
    return None


def test_files(folder: Path | str) -> list[str]:
    """Every web test file under ``folder``, but not in the vault, in git's own folder, or in a package."""
    out, root = [], os.fspath(folder)
    for at, dirs, names in os.walk(root):
        top = at == root
        dirs[:] = sorted(d for d in dirs if d != "node_modules" and not d.startswith(".") and not (top and d.casefold() == "vault"))
        out += [os.path.relpath(os.path.join(at, n), root) for n in sorted(names) if is_web_test(n)]
    return out


def command(argv: Iterable[str], check: Check, folder: Path | str) -> list[str]:
    """What's really run: the check's own command, asked for a report, on the named files, or on every test file there is."""
    argv = list(argv)
    files = list(dict.fromkeys(t.split("::", 1)[0] for t in named(argv, check))) or test_files(folder)
    flags = [a for a in argv[len(check.argv):] if a not in named(argv, check) and a not in ("--collect-only", "-q")]
    if not files:
        return []
    return [*check.argv, *_ASKED.get(check.argv[0], ()), *flags, *files]


# What a report says ---------------------------------------------------------------------------------------------------------------------

@dataclass
class Report:
    passed: list[str] = field(default_factory=list)  # path::name
    failed: dict[str, str] = field(default_factory=dict)  # path::name -> what it said
    skipped: list[str] = field(default_factory=list)
    unloaded: dict[str, str] = field(default_factory=dict)  # a file -> why it couldn't be loaded
    files: set[str] = field(default_factory=set)

    @property
    def ids(self) -> list[str]:
        return sorted([*self.passed, *self.failed, *self.skipped])


def _line(text: str) -> str:
    return " ".join(str(text or "").split())


def read(xml: str, root: str, ran: Iterable[str]) -> Report | None:
    """A JUnit report by test name, or None if it can't be read. ``ran``: the files that were asked for; one the report doesn't mention
    wasn't loaded."""
    if "<!DOCTYPE" in xml or "<!ENTITY" in xml:  # no runner writes one, and an entity can grow without end
        return None
    try:
        top = ET.fromstring(xml.strip())
    except (ET.ParseError, ValueError):
        return None
    ran, out, seen = [posixpath.normpath(r) for r in ran], Report(), {}

    def rel(path: str) -> str:
        path = path.removeprefix("file://")
        return posixpath.normpath(os.path.relpath(path, root) if os.path.isabs(path) else path)

    def walk(at: ET.Element, groups: tuple[str, ...], file: str) -> None:
        for e in at:
            if e.tag == "testsuite":
                name, own = _line(e.get("name", "")), e.get("file")
                here = rel(own) if own else rel(name) if rel(name) in ran else file
                walk(e, groups if rel(name) in ran or not name else (*groups, name), here)
            elif e.tag == "testcase":
                case(e, groups, file)

    def case(e: ET.Element, groups: tuple[str, ...], file: str) -> None:
        name = _line(e.get("name", "")) or "(no name)"
        given = e.get("file") or (e.get("classname") if rel(e.get("classname", "")) in ran else None)
        path = rel(given) if given else file or (ran[0] if len(ran) == 1 else "")
        out.files.add(path)
        bad = next((x for x in e if x.tag in ("failure", "error")), None)
        said = "" if bad is None else (_line(bad.get("message", "")) or _line(bad.text or ""))
        if rel(name) == path:  # ★ the file itself, not a test in it: it couldn't be loaded, or it has none
            if bad is not None:
                out.unloaded[path] = said
            return
        ident = f"{path}::{' > '.join((*groups, name))}"
        seen[ident] = seen.get(ident, 0) + 1
        if seen[ident] > 1:  # two of one name: each counts, so neither can go unnoticed
            ident = f"{ident} ({seen[ident]})"
        if any(x.tag == "skipped" for x in e):
            out.skipped.append(ident)
        elif bad is not None:
            out.failed[ident] = said + ("" if not (bad.text or "").strip() else "\n" + bad.text.strip("\n"))
        else:
            out.passed.append(ident)

    walk(top if top.tag == "testsuites" else _wrap(top), (), "")
    for f in ran:
        if f not in out.files:
            out.unloaded.setdefault(f, "the report doesn't mention it")
    return out


def _wrap(e: ET.Element) -> ET.Element:
    top = ET.Element("testsuites")
    top.append(e)
    return top


def _is(ident: str, wanted: str) -> bool:
    """Whether a test is the one named, or in the group or the file named."""
    return ident == wanted or ident.startswith((f"{wanted} > ", f"{wanted}::"))


LOADING = ("A test file that can't be loaded shows nothing: it isn't a failing test. Import what isn't there yet inside the test itself, "
           "with `await import(...)`, so that the test is what fails.")


def said(report: Report | None, exit_code: int, wanted: Iterable[str], tail: str, listing: bool = False) -> tuple[int, str]:
    """(an exit code, what's said), as pytest would: 0 passed, 1 a test failed, 4 a named test isn't there, 5 no tests, and ★ 3 when a
    file that was named couldn't be loaded. ``wanted``: the files or tests that were named; none: all of them. ``listing``: only which
    tests there are."""
    if report is None:
        return exit_code or CANT_LOAD, f"{tail.strip()}\nNo report by test name came back, so nothing here can be counted.\n"
    wanted = [posixpath.normpath(w.split("::", 1)[0]) + (f"::{_line(w.split('::', 1)[1])}" if "::" in w else "") for w in wanted]
    mine = lambda i: not wanted or any(_is(i, w) for w in wanted)  # noqa: E731
    files = {w.split("::", 1)[0] for w in wanted}
    broken = {f: why for f, why in sorted(report.unloaded.items()) if not wanted or f in files}
    if listing:
        return (0 if not broken else 2), "\n".join([*(i for i in report.ids if mine(i)), "", *(f"ERROR {f} - {why}" for f, why in broken.items())]) + "\n"
    passed, failed, skipped = ([i for i in group if mine(i)] for group in (report.passed, report.failed, report.skipped))
    there = [*passed, *failed, *skipped]
    absent = [w for w in wanted if not any(_is(i, w) for i in there) and w.split("::", 1)[0] not in broken]
    if absent and not broken:
        return 4, "".join(f"ERROR: not found: {w} (no match in any of {sorted(files)})\n" for w in absent) + "no tests ran in 0.0s\n"
    if not there and not broken:
        return 5, "no tests ran in 0.0s\n"
    out = [f"____ {i} ____\n{report.failed[i]}\n" for i in failed]
    out += [f"____ {f} couldn't be loaded ____\n{why}\n{LOADING}\n" for f, why in broken.items()]
    text = "\n".join(out)[:MAX_SAID]
    wrong = exit_code != 0 and not report.failed and not report.unloaded  # it says so itself, after its tests: an error outside them
    if wrong:
        text += f"\nEvery test passed, and the command itself still failed (exit {exit_code}):\n{tail.strip()[-4000:]}\n"
    counts = [f"{n} {word}" for n, word in ((len(failed), "failed"), (len(passed), "passed"), (len(skipped), "skipped"),
                                            (len(broken), "error" if len(broken) == 1 else "errors")) if n]
    lines = ["=== short test summary info ===", *(f"PASSED {i}" for i in passed), *(f"FAILED {i} - {_line(report.failed[i])[:300]}" for i in failed),
             *(f"ERROR {f} - it couldn't be loaded: {why[:300]}" for f, why in broken.items()), f"=== {', '.join(counts)} in 0.0s ==="]
    code = CANT_LOAD if broken and wanted else 1 if broken or failed or wrong else 0
    return code, text + "\n" + "\n".join(lines) + "\n"


# What no check looks at -----------------------------------------------------------------------------------------------------------------

def unchecked(files: Iterable[str], checks: Iterable[Check]) -> list[str]:
    """★ Of these files, the ones no check covers. They never count as passed: whoever says what was checked says these weren't."""
    checks = tuple(checks)
    return sorted(f for f in files if not is_test_file(f) and not any(c.covers_file(f) for c in checks))
