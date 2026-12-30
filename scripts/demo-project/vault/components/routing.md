---
type: component
status: accepted
created: "{{date}}"
related: ["[[decisions/only-routing-knows-a-trip]]", "[[components/data]]"]
shared_refs: []
project_refs: []
source: human
code: ["planner/routing/search.py", "planner/routing/trip.py", "planner/routing/network.py", "planner/routing/walking.py"]
---

# Routing

## Responsibility

Finds the trip that arrives first, and is the only part that knows what a trip is.

## Interface

`find(start, end, after)` gives a `Trip`, or None when nothing goes any more. A `Trip` is its legs.

## Notes

It goes through every ride of the day once, in the order they leave. A trip can't be turned into plain values yet.
