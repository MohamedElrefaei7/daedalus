"""`daedalus lint [project] [--all] [--json]` (commit 15): lint the active project's vault (or ``project``'s), the
shared vault, and the checkout its ``code:`` links point into; ``--all`` lints every registered project. It only
reads. Exit status 1 if any finding is an error, else 0."""

from __future__ import annotations

import argparse
import json
from typing import Callable

from daedalus.core import activity, lint
from daedalus.core.registry import RegistryError, load_registry
from daedalus.core.state import StateError, load_session


def main(argv: list[str] | None = None, out: Callable[[str], None] | None = None) -> int:
    out = out or (lambda s: print(s, flush=True))
    parser = argparse.ArgumentParser(prog="daedalus lint", description="Lint vaults and their code links (read-only).")
    parser.add_argument("project", nargs="?", help="the project to lint (default: the active one)")
    parser.add_argument("--all", action="store_true", help="every registered project and the shared vault")
    parser.add_argument("--json", action="store_true", help="the findings as JSON, for scripts")
    parser.add_argument("--registry", help=argparse.SUPPRESS)
    parser.add_argument("--state", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        registry = load_registry(args.registry)
        project = args.project
        if not args.all and project is None:
            project = load_session(args.registry, args.state).active
        if project is not None and project not in registry.projects:
            raise RegistryError(f"no project {project!r} in the registry")
    except (RegistryError, StateError) as e:
        out(f"error: {e}")
        return 2
    with activity.mohamed():
        findings = lint.lint(registry, project, everything=args.all)
    if args.json:
        out(json.dumps({"findings": [f.as_dict() for f in findings], "summary": lint.summary(findings)}, indent=2))
    else:
        for text, _sev in lint.report(findings):
            out(text)
    return 1 if any(f.severity == "error" for f in findings) else 0
