---
type: component
status: accepted
created: "{{date}}"
related: ["[[components/page]]"]
shared_refs: []
project_refs: []
source: human
code: ["planner/words/times.py", "planner/words/legs.py", "docs/using.md"]
---

# Words and the guide

## Responsibility

How times and trips are said, and the guide for whoever uses it.

## Interface

`legs.trip(trip)` and `legs.leg(leg)` give a sentence; `times.clock(minute)` gives 09:05.

## Notes

The guide has a part for everything somebody can do on the page. `tests/test_guide.py` lists its parts.
