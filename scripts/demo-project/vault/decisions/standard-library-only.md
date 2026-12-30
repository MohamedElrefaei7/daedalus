---
type: decision
status: accepted
created: "{{date}}"
related: ["[[components/page]]"]
shared_refs: []
project_refs: []
source: human
category: dependency
---

# Python's standard library is enough

## Context

It should start on any computer with Python, with nothing to install.

## Decision

The app uses no packages. pytest is for the tests alone.

## Consequences

The page is plain HTML with forms and no JavaScript.
