---
type: decision
status: accepted
created: "{{date}}"
related: ["[[components/routing]]", "[[components/data]]"]
shared_refs: []
project_refs: []
source: human
category: interface
---

# Only routing knows what a trip is

## Context

The page shows trips, and other parts pass them on.

## Decision

Routing makes trips. When a trip has to be kept or sent, routing turns it into plain values and back into a trip. Data keeps plain values and never looks inside them.

## Consequences

The page asks data for the values and routing for the trip. `planner/data/` never imports from `planner/routing/`.
