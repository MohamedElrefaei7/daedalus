# How it works

- `planner/data/` has the stops, the lines and the shelf, where the app keeps what it needs next time.
- `planner/routing/` finds the trip that arrives first. It goes through every ride of the day once, in the order they leave.
- `planner/web/` is the page.
- `planner/words/` is how times and trips are said on it.
