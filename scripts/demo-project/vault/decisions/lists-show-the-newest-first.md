---
type: decision
status: accepted
created: "{{date}}"
related: ["[[components/page]]"]
shared_refs: []
project_refs: []
source: human
category: product
---

# Lists show the newest first

## Context

A rider looks at the page for a few seconds.

## Decision

A list is on the first page, under the search, with the newest on top. Its heading is two words for what's in it. It keeps ten: one more pushes out the oldest, and nothing is removed by hand. An empty list isn't shown at all. Pressing something in a list opens it on a page of its own.

## Consequences

There's nothing to tidy up.
