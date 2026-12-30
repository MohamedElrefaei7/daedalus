"""run(): every command an agent triggers runs here, sandboxed, or not at all.

run(session, argv, worktree), in order. Every refusal comes before any spawn
that it can stop:
  1. Load daedalus.toml from your checkout (missing: refused, with how to add it).
  2. Rule 7's shape and name checks (no venv needed).
  3. The worktree must be the session's worktree or the active repo, and not
     the home folder or above it.
  4. Make sure the venv for the current uv.lock exists (`uv sync --frozen`,
     unsandboxed, only when the lock's hash is new).
  5. Rule 7's pin: the program is <venv>/bin/<name>, or it's refused.
  6. Preflight, once per process: `sandbox-exec -p "(version 1)(allow default)"
     /usr/bin/true`. If it fails, this and every later run refuse: Daedalus
     never runs a command unsandboxed.
  7. A fresh run folder (mkdtemp, realpath) holding the profile and tmp/,
     the only writable place, which is also HOME and TMPDIR.
  8. Execute `/usr/bin/sandbox-exec -f <profile> -D ... -- <pinned> <args>` in
     exec form, cwd=worktree, in its own session, with an environment built from
     scratch, rlimits (CPU = timeout_s, open files, 512 MB file size), and the
     timeout. A profile that fails to load (exit 65 or 71 with a
     "sandbox-exec:" message) is SandboxUnavailable, never a result.
  9. ★ Whatever the outcome, kill every process of the run that left its group (marks.py).
 10. Keep the last 2 MB of stdout and stderr, and delete the run folder.
"""

from __future__ import annotations

import os
import shlex
import shutil
import stat
import sys
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Iterable, Iterator, Sequence

from ..core import activity, checks
from ..core.policy import authorize_command, check_argv
from ..core.session import Session
from . import approved, marks, packages, profile, venv as venvs
from .config import FILENAME, ProjectConfig, load_config
from .errors import SandboxError, SandboxUnavailable
from .exec import Completed, Executor, Limits, spawn

SANDBOX_EXEC = "/usr/bin/sandbox-exec"
PREFLIGHT = [SANDBOX_EXEC, "-p", "(version 1)(allow default)", "/usr/bin/true"]
UNAVAILABLE = "sandbox unavailable — Daedalus won't run commands unsandboxed"
ENV_KEYS = ("PATH", "HOME", "TMPDIR", "LANG", "PYTHONDONTWRITEBYTECODE", "PYTEST_ADDOPTS")

_preflight: str | None = None  # None: not run yet; "" passed; otherwise why it failed (sticky)
_uv_python_dir: str | None = None


@dataclass(frozen=True)
class RunResult:
    exit_code: int
    stdout_tail: str
    stderr_tail: str
    duration_s: float
    timed_out: bool


def settings(session: Session, copy: str | os.PathLike[str] | None = None) -> ProjectConfig:
    """★ The project's daedalus.toml for a command in ``copy``: your checkout's, or what Daedalus wrote for a plan you approved
    (``approved``). A file an agent changed is neither."""
    copy = Path(copy) if copy is not None else session.worktree
    config = load_config(approved.place(session.active, session.active_repo, copy, FILENAME))
    if not config.has_python or any(has_python(p) for p in dict.fromkeys((copy or session.active_repo, session.active_repo))):
        return config
    return replace(config, has_python=False)


def has_python(folder: Path) -> bool:
    """Whether a project has anything in Python: its project file, its lock, or one file of it outside vault/."""
    if any((folder / name).is_file() for name in ("pyproject.toml", "uv.lock")):
        return True
    for at, dirs, names in os.walk(folder):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d != "node_modules" and not (at == os.fspath(folder) and d.casefold() == "vault")]
        if any(n.endswith(".py") for n in names):
            return True
    return False


# What a web project's commands get on top (commit 26a): nothing asks for a newer version, waits for an answer, or colours its words.
WEB_ENV = {"CI": "1", "NO_COLOR": "1", "npm_config_update_notifier": "false", "npm_config_offline": "true", "npm_config_audit": "false",
           "npm_config_fund": "false"}


def child_env(venv: Path, run_tmp: Path) -> dict[str, str]:
    """The child's whole environment. Nothing is inherited from the host."""
    return {
        "PATH": f"{venv}/bin:/usr/bin:/bin",
        "HOME": str(run_tmp),
        "TMPDIR": str(run_tmp),
        "LANG": "en_US.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        # ★ --ignore: pytest never walks into vault/ (which it can't read), whatever the project's settings say (commit 22e).
        "PYTEST_ADDOPTS": "-p no:cacheprovider --ignore=vault",
    }


def preflight(executor: Executor) -> None:
    global _preflight
    if _preflight is None:
        if not os.access(SANDBOX_EXEC, os.X_OK):
            _preflight = f"{SANDBOX_EXEC} is missing"
        else:
            try:
                done = executor(PREFLIGHT, cwd=Path("/"), env={"PATH": "/usr/bin:/bin"}, timeout_s=10, limits=None)
                _preflight = "" if done.exit_code == 0 and not done.timed_out else (
                    f"the preflight exited {done.exit_code}: {done.stderr_tail.strip()[:300]}")
            except OSError as e:
                _preflight = f"the preflight couldn't start: {e}"
            if not _preflight and executor is spawn:  # a fake starts nothing to find
                try:
                    marks.prove(SANDBOX_EXEC)
                except (SandboxError, OSError) as e:
                    _preflight = str(e)
    if _preflight:
        raise SandboxUnavailable(f"{UNAVAILABLE} ({_preflight})")


def uv_python_dir(executor: Executor) -> str:
    """`uv python dir`, realpath'd (it may not exist: then uv has no Pythons of its own)."""
    global _uv_python_dir
    if _uv_python_dir is None:
        done = executor(["uv", "python", "dir"], cwd=Path("/"), env=dict(os.environ), timeout_s=30, limits=None)
        out = done.stdout_tail.strip().splitlines()
        if done.exit_code != 0 or not out:
            raise SandboxError(f"`uv python dir` failed ({done.exit_code}): {done.stderr_tail.strip()[:300]}")
        _uv_python_dir = profile.real(out[-1])
    return _uv_python_dir


def check_worktree(session: Session, worktree: str | os.PathLike[str]) -> Path:
    wt = Path(profile.real(worktree))
    allowed = [p for p in (session.worktree, session.active_repo) if p is not None]
    if not any(wt == Path(profile.real(p)) for p in allowed):
        raise SandboxError(f"{wt} isn't this session's worktree or the active repo "
                           f"({', '.join(str(p) for p in allowed)}); commands run only there")
    home = profile.home()
    if wt == home or wt in home.parents:
        raise SandboxError(f"{wt} contains the home folder, so the sandbox couldn't keep home unreadable")
    if not wt.is_dir():
        raise SandboxError(f"{wt} isn't a directory")
    return wt


def _force_rmtree(path: Path) -> None:
    """Delete the run folder even if the run made parts of it read-only or immutable."""
    def fix(func, p, _exc):
        for target in {p, os.path.dirname(p)}:
            try:
                if hasattr(os, "lchflags"):
                    os.lchflags(target, 0)
                os.chmod(target, stat.S_IRWXU, follow_symlinks=False)
            except (OSError, NotImplementedError):
                pass
        func(p)

    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=fix)
    else:  # Python 3.11 is supported; onerror is deprecated from 3.12
        shutil.rmtree(path, onerror=fix)


def _profile_failed(done: Completed) -> bool:
    return done.exit_code in (65, 71) and done.stderr_tail.lstrip().startswith("sandbox-exec:")


@dataclass(frozen=True)
class Prepared:
    """Everything one sandboxed command is started with."""

    argv: list[str]
    cwd: Path
    env: dict[str, str]
    report: Path = Path(os.devnull)  # where a check writes which tests ran


@dataclass(frozen=True)
class _Place:
    """What one command runs from: the Python environment, or Node and the page's packages."""

    program: Path
    venv: Path | None = None
    packages: tuple[packages.Installed, ...] = ()
    cache: Path | None = None


def _place(session: Session, argv: Sequence[str], wt: Path, config: ProjectConfig, executor: Executor) -> _Place:
    """Steps 4 and 5. ★ Python's environment first, exactly as before; a program it hasn't is looked for in the page's packages. Node and its
    npm are the only programs from the computer itself, and only when daedalus.toml allows them."""
    name, repo = argv[0], session.active_repo
    web = packages.folders(session.active, repo, wt)
    if name not in ("node", "npm"):
        source = approved.place(session.active, repo, wt, "uv.lock")
        if (source / "uv.lock").is_file() or not web:
            venv = venvs.ensure_venv(session.active, source, executor)
            if not web or os.access(venv / "bin" / name, os.X_OK):
                return _Place(authorize_command(argv, config, venv), venv)
    installed = tuple(packages.Installed(folder, packages.ensure(session.active, at, executor)) for folder, at in web)
    cache = None
    if installed and wt != Path(profile.real(repo)):  # ★ your own checkout never gets links
        cache = packages.link(wt, list(installed))
    program = packages.node(name) if name in ("node", "npm") else packages.program(list(installed), name)
    return _Place(authorize_command(argv, config, None, program), None, installed, cache)


def not_installed(session: Session, programs: Iterable[str]) -> list[str]:
    """Which of these the project doesn't have, as far as that's known without building anything (``venvs.not_installed``)."""
    programs, repo = set(programs), session.active_repo
    source = approved.place(session.active, repo, session.worktree, "uv.lock")
    ours = {p for p in programs if p in ("node", "npm")}
    gone = set(venvs.not_installed(session.active, source, programs - ours))
    if gone and (web := packages.folders(session.active, repo, session.worktree)):
        try:
            built = [packages.Installed(f, m / "node_modules") for f, at in web if ((m := packages.path_of(session.active, at)) / venvs.READY).is_file()]
        except (SandboxError, OSError):
            built = []
        gone = {p for p in gone if packages.program(built, p) is None} if len(built) == len(web) else set()
    return sorted(gone | {p for p in ours if packages.find(p) is None})


def ready(session: Session, argv: Sequence[str], worktree: str | os.PathLike[str], executor: Executor | None = None) -> Path:
    """Rule 7 on ``argv``, with everything it needs installed: the program it would run as. Nothing is run."""
    config = settings(session, worktree)
    check_argv(argv, config)
    return _place(session, argv, Path(profile.real(worktree)), config, executor or spawn).program


@contextmanager
def prepared(session: Session, argv: Sequence[str], worktree: str | os.PathLike[str], config: ProjectConfig, executor: Executor) -> Iterator[Prepared]:
    """★ The one way a command gets its sandbox: steps 2 to 7, and 9 and 10 once the ``with`` ends, whatever the outcome."""
    check_argv(argv, config)  # 2
    wt = check_worktree(session, worktree)  # 3
    at = _place(session, argv, wt, config, executor)  # 4 and 5
    program, venv = at.program, at.venv
    preflight(executor)  # 6

    home = profile.home()
    pythons = [uv_python_dir(executor)]
    base = venvs.base_python_prefix(venv) if venv is not None else None
    if base is not None and (base == home or home in base.parents):
        pythons.append(str(base))

    run_dir = Path(profile.real(tempfile.mkdtemp(prefix="daedalus-run-")))  # 7
    mark = marks.new()
    try:
        run_tmp = run_dir / "tmp"
        run_tmp.mkdir(mode=0o700)
        env = child_env(venv or run_tmp, run_tmp)
        more: dict[str, Any] = {}
        if venv is None:
            env.update(WEB_ENV, npm_config_cache=str(run_tmp / ".npm"), PATH=_web_path(run_dir, wt, at.packages))
            more = {"packages": tuple(str(p.modules) for p in at.packages), "cache": str(at.cache or ""), "reads": packages.node_reads()}
        inputs = profile.ProfileInputs(str(home), str(wt), str(venv or run_tmp), str(run_tmp), tuple(pythons),
                                       config.allow_localhost, mark, **more)
        profile_file = run_dir / "profile.sb"
        profile_file.write_text(profile.render(inputs))
        report = run_tmp / "daedalus-report.xml"
        args = [a.replace(checks.REPORT, str(report)) for a in argv[1:]]
        yield Prepared(profile.sandbox_argv(profile_file, inputs, program, args), wt, env, report)
    finally:
        try:
            marks.kill(mark)  # 9
            marks.done(mark)
        finally:
            _force_rmtree(run_dir)  # 10


def _web_path(run_dir: Path, wt: Path, installed: Sequence[packages.Installed]) -> str:
    """The packages' own programs, then Node and npm alone: not what else is in their folder."""
    bins = run_dir / "bin"
    bins.mkdir(exist_ok=True)
    for name in ("node", "npm"):
        if (path := packages.find(name)) is not None:
            os.symlink(path, bins / name)
    return ":".join([*(str(wt / p.folder / "node_modules" / ".bin") for p in installed), str(bins), "/usr/bin", "/bin"])


@activity.recorded("run", lambda s, argv, *a, **k: ("command", shlex.join(argv)))
def run(session: Session, argv: Sequence[str], worktree: str | os.PathLike[str], *,
        config: ProjectConfig | None = None, executor: Executor | None = None) -> RunResult:
    """Run ``argv`` sandboxed in ``worktree``, for the session's active project. Front ends never pass ``config``."""
    executor = executor or spawn
    config = config if config is not None else settings(session, worktree)  # 1
    check = checks.of(argv, config.tests) if isinstance(argv, (list, tuple)) else None
    if check is not None and check.reads == checks.JUNIT:
        return _by_name(session, list(argv), Path(profile.real(worktree)), config, check, executor)
    done, _ = _go(session, argv, worktree, config, executor)
    return RunResult(done.exit_code, done.stdout_tail, done.stderr_tail, round(done.duration_s, 3), done.timed_out)


MAX_REPORT = 32 * 1024 * 1024


def _go(session: Session, argv: Sequence[str], worktree: str | os.PathLike[str], config: ProjectConfig, executor: Executor) -> tuple[Completed, str | None]:
    with prepared(session, argv, worktree, config, executor) as p:
        done = executor(p.argv, cwd=p.cwd, env=p.env, timeout_s=config.timeout_s, limits=Limits(config.timeout_s))  # 8
        try:
            report = p.report.read_text("utf-8", errors="replace") if not p.report.is_symlink() and p.report.stat().st_size <= MAX_REPORT else None
        except OSError:
            report = None
    if _profile_failed(done):
        raise SandboxUnavailable(f"{UNAVAILABLE} (the profile didn't load: {done.stderr_tail.strip()[:300]})")
    return done, report


def _by_name(session: Session, argv: list[str], wt: Path, config: ProjectConfig, check: checks.Check, executor: Executor) -> RunResult:
    """★ A web check (commit 26a): it's asked for a report by test name, and what it says is put as pytest would put it (``checks.said``), so
    everything that reads a test run reads this one."""
    check_argv(argv, config)
    wanted, listing = checks.named(argv, check), "--collect-only" in argv
    gone = [w for w in wanted if not (wt / w.split("::", 1)[0]).is_file()]
    if gone:
        code, out = 4, "".join(f"ERROR: file or directory not found: {w}\n" for w in gone) + "no tests ran in 0.0s\n"
        return RunResult(code, out, "", 0.0, False)
    real = checks.command(argv, check, wt)
    if not real:
        return RunResult(5, "no tests ran in 0.0s\n", "", 0.0, False)
    done, xml = _go(session, real, wt, config, executor)
    tail = f"{done.stdout_tail}\n{done.stderr_tail}"
    ran = [a for a in real if a in {*checks.test_files(wt), *(w.split("::", 1)[0] for w in wanted)}]
    code, out = checks.said(None if xml is None else checks.read(xml, str(wt), ran), done.exit_code, wanted, tail, listing)
    return RunResult(code, out, "", round(done.duration_s, 3), done.timed_out)

