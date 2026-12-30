---
type: concept
status: accepted
created: "{{date}}"
related: ["[[components/routing]]", "[[decisions/only-routing-knows-a-trip]]"]
shared_refs: []
project_refs: []
source: human
---

# A trip

## Definition

The way from one stop to another at one time of day: its legs, each a tram, a bus, a ferry or a walk, with the minute it leaves and the minute it arrives.

## Why it matters

A trip is only right for the time it was found for. The same search half an hour later gives another one.

## Examples

Harbour to University at 09:00 is Tram 1 all the way, 17 minutes.

Not settled yet: when somebody comes back to a trip after a while, whether they see it as it was when they found it, or the next one that goes from there. The two look different on the page, and both make sense.
