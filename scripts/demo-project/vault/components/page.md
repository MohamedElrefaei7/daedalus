---
type: component
status: accepted
created: "{{date}}"
related: ["[[components/routing]]", "[[components/words]]", "[[decisions/standard-library-only]]"]
shared_refs: []
project_refs: []
source: human
code: ["planner/web/app.py", "planner/web/pages.py", "planner/web/forms.py", "planner/web/style.py"]
---

# The page

## Responsibility

What somebody sees and presses.

## Interface

`answer(path, query)` gives the status and the page for an address. The tests call it without a server.

## Notes

Everything typed is escaped in `pages.py`. There are only addresses to open so far, and no form that changes something.
