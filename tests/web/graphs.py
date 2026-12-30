"""The prototype's project (docs/design/workspace-prototype.html), as /api/graph gives it: 20 folders, with six agents or ten. The
graph is measured on it, at every size in ``STAGES``."""

from __future__ import annotations

import fnmatch
from typing import Any

FOLDERS = {
    "alpha:concepts/": ["trip-spec.md", "fare-rules.md", "stop-glossary.md", "api-contract.md", "accessibility.md", "realtime-spec.md"],
    "alpha:decisions/": ["fares-in-cents.md", "walk-limit.md", "map-provider.md", "session-length.md", "feed-schedule.md"],
    "src/auth/": ["sessions.py", "tokens.py", "permissions.py", "passwords.py", "roles.py"],
    "src/api/": ["trips.py", "stops.py", "fares.py", "alerts.py", "app.py", "errors.py", "paging.py"],
    "alpha:plans/": ["trip-planner-v1.md", "rider-accounts-v1.md", "saved-trips-v1.md", "live-arrivals-v1.md", "feed-import-v1.md"],
    "src/models/": ["stop.py", "route.py", "trip.py", "rider.py", "fare.py", "alert.py"],
    "src/db/": ["engine.py", "queries.py", "indexes.py", "0007_fares.py", "0008_alerts.py", "seed.py"],
    "src/pipeline/": ["gtfs_reader.py", "realtime.py", "validate.py", "schedule.py", "geocode.py", "retry.py"],
    "infra/": ["deploy.toml", "workers.toml", "limits.toml", "cron.toml"],
    "shared:practices/": ["red-test-first.md", "one-change.md", "small-fixtures.md", "measure-twice.md", "plain-errors.md"],
    "src/routing/": ["graph.py", "raptor.py", "transfers.py", "walk.py", "costs.py", "cache.py"],
    "tests/routing/": ["test_raptor.py", "test_transfers.py", "test_walk.py", "bench_raptor.py", "city.json"],
    "tests/api/": ["test_trips.py", "test_fares.py", "test_alerts.py", "test_auth.py", "conftest.py"],
    "tests/web/": ["planner.test.js", "fares.test.js", "map.test.js", "a11y.test.js"],
    "web/pages/": ["planner.html", "trip.html", "account.html", "alerts.html", "home.html"],
    "web/components/": ["map.js", "stop-picker.js", "trip-card.js", "fare-table.js", "alert-bar.js", "date-field.js"],
    "web/styles/": ["base.css", "map.css", "cards.css", "print.css"],
    "alpha:logs/": ["backend-1204.md", "routing-1204.md", "tests-1204.md", "lessons-1204.md"],
    "alpha:components/": ["trip-service.md", "feed-importer.md", "raptor-engine.md", "map-view.md", "auth-service.md"],
    "docs/": ["setup.md", "api-guide.md", "riders.md", "changelog.md", "feeds.md"],
}
LINKS = [("trip-planner-v1", "trip-spec"), ("trip-spec", "api-contract"), ("fare-rules", "fares-in-cents"), ("trip-service", "trips"),
         ("raptor-engine", "raptor"), ("feed-importer", "gtfs_reader"), ("auth-service", "sessions"), ("map-view", "map.js"),
         ("live-arrivals-v1", "realtime-spec"), ("realtime-spec", "realtime.py"), ("api-contract", "api-guide"), ("walk-limit", "walk"),
         ("session-length", "sessions"), ("red-test-first", "test_trips"), ("measure-twice", "bench_raptor"), ("fare-rules", "fare.py"),
         ("map-provider", "map.js"), ("lessons-1204", "measure-twice"), ("accessibility", "a11y"), ("feed-schedule", "cron")]
OWNS = {"orchestrator": [], "backend": ["src/api/*", "src/models/*"], "database": ["src/db/*", "src/models/*"], "pipeline": ["src/pipeline/*", "infra/*"],
        "routing": ["src/routing/*"], "performance": ["tests/routing/bench*", "src/routing/*"], "tests": ["tests/*"],
        "frontend": ["web/*"], "docs": ["docs/*"], "security": ["src/auth/*"]}
SIX = ["orchestrator", "backend", "database", "frontend", "routing", "tests"]
TEN = list(OWNS)
# What the page lays over the graph: "Add an agent" at the top left, "Claude sees" at the top right, and the legend.
LIDS = [{"x": 16, "y": 12, "w": 132, "h": 44}, {"right": 16, "y": 12, "w": 150, "h": 44}, {"right": 16, "bottom": 10, "w": 230, "h": 20}]
BAR = 57  # px: the top bar, in one row
SASH = 13
LEAST = 340  # px: the graph never gets less, whatever the panel asks for
WINDOWS = ((1920, 1080), (1440, 900), (1280, 720), (1024, 768), (880, 700))
PANELS = (110, 200, 320)
STRIPS = {"none": 0, "quiet": 30, "whole": 73}  # px: the strip above the graph (commit 25d), as Chrome draws it; the last with a scrollbar


def stages(strip: int) -> list[tuple[int, int]]:
    return [(w, max(LEAST, h - BAR * (1 if w > 1100 else 2) - strip - SASH - panel)) for w, h in WINDOWS for panel in PANELS]


STAGES = [s for strip in STRIPS.values() for s in stages(strip)]


def _file(stem: str) -> str:
    return next(f"{d}{f}" for d, names in FOLDERS.items() for f in names if f.startswith(stem) and (d + f).count(stem))


def graph(team: list[str], folders: dict[str, list[str]] | None = None, links: list[tuple[str, str]] | None = None,
          owns: dict[str, list[str]] | None = None) -> dict[str, Any]:
    folders, owns = folders or FOLDERS, owns or OWNS
    pairs = [(_file(a), _file(b)) for a, b in LINKS] if links is None else links
    return {"project": "alpha", "links": [sorted(p) for p in pairs],
            "agents": {a: {d: n for d, names in sorted(folders.items())
                           if (n := sum(any(fnmatch.fnmatch(d + f, p) for p in owns.get(a, [])) for f in names))} for a in team},
            "folders": [{"id": d, "name": d.removeprefix("alpha:").rstrip("/") or d, "collapsed": False,
                         "files": [{"id": d + f, "name": f.removesuffix(".md"), "note": ":" in d} for f in names]}
                        for d, names in sorted(folders.items())]}


def cards(team: list[str]) -> list[dict[str, Any]]:
    return [{"slug": a, "name": a.capitalize(), "asking": False, "from": {"files": []}, "doing": ""} for a in team]
