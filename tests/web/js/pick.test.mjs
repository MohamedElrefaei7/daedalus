// The Context tab's picker (commit 16b): the diff on the tree, the one button, the totals. Run by
// tests/web/test_js.py with `node --test`, only when Node is installed.
import { test } from "node:test";
import assert from "node:assert/strict";

import { changeLine, pickButton, pickMarks, pickTotals } from "../../../src/daedalus/web/static/pick.js";

const PICK = {
  id: "k1", status: "applied", tokens_before: 1200, tokens_after: 15400,
  changes: [{ op: "add", kind: "code", path: "src/app.py", reason: "the CLI" },
    { op: "remove", kind: "code", path: "src/old.py", reason: "unrelated" }],
};

test("the tree shows the latest pick: additions highlighted, removals struck, each with its reason", () => {
  const m = pickMarks(PICK);
  assert.deepEqual(m.get("src/app.py"), { op: "add", reason: "the CLI", cls: "pick-add" });
  assert.deepEqual(m.get("src/old.py"), { op: "remove", reason: "unrelated", cls: "pick-remove" });
  assert.equal(pickMarks({ ...PICK, status: "undone" }).size, 0, "an undone pick leaves no marks");
  assert.equal(pickMarks(undefined).size, 0);
  assert.equal(changeLine(PICK.changes[1]), "− src/old.py — unrelated");
});

test("Undo once applied, Apply anyway past the soft cap, and the totals against the cap", () => {
  assert.deepEqual(pickButton(PICK), { label: "Undo", name: "context_undo", args: { id: "k1" } });
  assert.deepEqual(pickButton({ ...PICK, status: "over_cap" }),
    { label: "Apply anyway", name: "context_pick", args: { id: "k1", anyway: true } });
  assert.equal(pickButton({ ...PICK, status: "undone" }), null);
  assert.equal(pickTotals(PICK, 15000), "≈1,200 → ≈15,400 tokens of ≈15,000 — over the soft cap · applied");
  assert.equal(pickTotals({ ...PICK, status: "over_cap", tokens_after: 900 }, 15000),
    "≈1,200 → ≈900 tokens of ≈15,000 · over the soft cap: not applied");
});
