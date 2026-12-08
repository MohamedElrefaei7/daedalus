// The Context tab's picker (commit 16b), as plain functions so `node --test` checks them without a DOM. The server
// decides everything: it checks every entry, applies a pick through /context pick (or holds it past the soft cap),
// and Undo is /context undo. These only say what to show.

// The latest pick's changes, by path, for the diff on the tree: additions highlighted, removals struck through,
// each with its reason on hover. Only while the pick is applied or waiting for Apply anyway.
export function pickMarks(pick) {
  const marks = new Map();
  if (!pick || !["applied", "over_cap"].includes(pick.status)) return marks;
  for (const c of pick.changes) marks.set(c.path, { op: c.op, reason: c.reason, cls: c.op === "add" ? "pick-add" : "pick-remove" });
  return marks;
}

// The pick's one button: Undo once it's applied, Apply anyway while it waits past the soft cap.
export function pickButton(pick) {
  if (pick.status === "applied") return { label: "Undo", name: "context_undo", args: { id: pick.id } };
  if (pick.status === "over_cap") return { label: "Apply anyway", name: "context_pick", args: { id: pick.id, anyway: true } };
  return null;
}

const STATUS = {
  proposed: "proposed", applied: "applied", over_cap: "over the soft cap: not applied", undone: "undone",
};

// The pick's totals line: the set before and after, in ≈ tokens, against the soft cap.
export function pickTotals(pick, softCapTokens) {
  const n = (x) => x.toLocaleString("en-US");
  const over = pick.tokens_after > softCapTokens ? " — over the soft cap" : "";
  return `≈${n(pick.tokens_before)} → ≈${n(pick.tokens_after)} tokens of ≈${n(softCapTokens)}${over} · ${STATUS[pick.status] || pick.status}`;
}

// One change as a line of text: "+ src/app.py — why".
export function changeLine(c) {
  return `${c.op === "add" ? "+" : "−"} ${c.path} — ${c.reason}`;
}
