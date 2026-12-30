---
type: component
status: accepted
created: "{{date}}"
related: ["[[decisions/kept-on-the-shelf]]"]
shared_refs: []
project_refs: []
source: human
code: ["planner/data/stops.py", "planner/data/lines.py", "planner/data/shelf.py"]
---

# Data

## Responsibility

The stops and lines of Larkhaven, and whatever is kept between two visits.

## Interface

`STOPS` and `named(text)`, `LINES` and `Line.departures()`, and the shelf: `get(name, default)` and `put(name, value)`.

## Notes

The shelf is in the computer's temporary folder unless PLANNER_SHELF names another. The tests give each test its own.
