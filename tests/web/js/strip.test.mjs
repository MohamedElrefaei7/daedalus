// The strip above the graph (commit 25d): what the server says, in its order, and a press that leads there. Run by test_js.py.
import { test } from "node:test";
import assert from "node:assert/strict";

import { createStrip } from "../../../src/daedalus/web/static/strip.js";
import { createStack } from "../../../src/daedalus/web/static/decisions.js";
import { all, click, fakeDoc, seen } from "./fakedom.mjs";

const WORDS = { label: "How each plan is going", handled: "Handled for you", one: "1 thing", many: "{n} things", bar: "{done} of {parts} parts finished" };
const block = (id, name, says, more = {}) => ({ id, name, says, tone: "", done: null, parts: 0, go: { to: "decision", ref: id }, needs: false, ...more });
const strip = (blocks, more = {}) => ({ blocks, more: "", more_needs: false, quiet: "", words: WORDS, ...more });
function page() {
  const doc = fakeDoc(), box = doc.createElement("nav"), went = [];
  const s = createStrip({ doc, box, go: (to) => went.push(to) });
  return { doc, box, went, s, blocks: () => all(box, (e) => e.tag === "button") };
}

test("one block each, in the server's order, then how many more, and what was handled last", () => {
  const p = page();
  p.s.set(strip([block("a", "Fares", "Stuck. Needs your choice", { tone: "warn" }), block("b", "Trips", "Nearly done", { done: 3, parts: 4 })], { more: "2 more", more_needs: true }), 3);
  assert.deepEqual(p.blocks().map((b) => b.children[0].textContent), ["Fares", "Trips", "2 more", "Handled for you"]);
  assert.deepEqual(p.blocks().map((b) => b.children[1].textContent), ["Stuck. Needs your choice", "Nearly done", "", "3 things"]);
  const bars = p.blocks().map((b) => b.children[2]);
  assert.deepEqual([bars[0].hidden, bars[1].hidden, bars[1].value, bars[1].max, bars[1].getAttribute("aria-label")], [true, false, 3, 4, "3 of 4 parts finished"]);
  for (const b of p.blocks()) click(b);
  assert.deepEqual(p.went, [{ to: "decision", ref: "a" }, { to: "decision", ref: "b" }, { to: "plans", ref: "" }, { to: "decision", ref: "handled" }]);
  p.s.set(strip([]), 1);
  assert.deepEqual(p.blocks().map((b) => seen(b)), ["Handled for you|1 thing"]);
});

test("★ after another one is settled, a block still leads to its own", () => {
  const p = page();
  p.s.set(strip([block("a", "Fares", "x"), block("b", "Trips", "y")]));
  const trips = p.blocks()[1];
  p.s.set(strip([block("b", "Trips", "y")]));
  assert.equal(p.blocks()[0], trips, "the block he's about to press was made again");
  click(p.blocks()[0]);
  assert.deepEqual(p.went, [{ to: "decision", ref: "b" }]);
});

test("with nothing running and nothing waiting it's one small line, and it's gone without a project", () => {
  const p = page();
  p.s.set(strip([], { quiet: "Nothing needs you" }));
  assert.equal(seen(p.box), "Nothing needs you");
  assert.ok(p.box.classList.contains("quiet"));
  p.s.set(strip([block("a", "<b>Fares</b>", "Being built")]));
  assert.ok(!p.box.classList.contains("quiet") && seen(p.box).startsWith("<b>Fares</b>|"), "a name isn't text");
  p.s.set({});
  assert.ok(p.box.hidden);
});

test("★ what a block leads to is opened, or nothing is: never another one in its place", () => {
  const doc = fakeDoc(), box = doc.createElement("div");
  const stack = createStack({ doc, box, empty: "", scroller: null });
  const entry = (id) => ({ id, small: "", title: id, body: doc.createElement("div") });
  stack.set([entry("a"), entry("b")]);
  assert.ok(stack.only("b"));
  assert.equal(stack.current(), "b");
  assert.ok(!stack.only("gone"));
  assert.equal(stack.current(), null, "another one was opened in its place");
  stack.set([entry("a"), entry("b"), entry("c")]);
  assert.equal(stack.current(), null);
});
