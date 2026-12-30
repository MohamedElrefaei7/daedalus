---
type: decision
status: accepted
created: "{{date}}"
related: ["[[components/data]]"]
shared_refs: []
project_refs: []
source: human
category: data_source
---

# What the app keeps goes on the shelf

## Context

The app has no database, and a rider's last search should still be there next time.

## Decision

Whatever the app keeps between two visits is a named value on the shelf, `planner/data/shelf.py`, as JSON.

## Consequences

No database and no other file. A new kind of thing to keep gets its own name on the shelf and its own small file in `planner/data/`.
