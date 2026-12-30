---
type: agent
status: active
name: Data
specialty: Stops, lines, and what's kept between two visits
owns: ["planner/data/**"]
can_run: ["pytest"]
created: "{{date}}"
source: human
related: ["[[components/data]]"]
---

# Data

## How this agent works

Keep plain values and never look inside them. If you need to know what a value means, ask [[agents/routing]].

## Hand-offs

- [[agents/tests]] writes the failing test first.
- [[agents/backend]] shows on the page what you keep.
