// Today's tokens by agent (commit 22.0). Breaks 3 and 5's half in the page.
import { test } from "node:test";
import assert from "node:assert/strict";

import { BIGGEST, createRings, ring, slices, tone } from "../../../src/daedalus/web/static/rings.js";
import { all, byClass, fakeDoc, find } from "./fakedom.mjs";

const row = (i, input, output) => ({ name: `Agent ${i}`, colour: i, input, output });
const rows = Array.from({ length: 9 }, (_, i) => row(i + 1, 1000 - i * 90, 90 - i * 7));
const sum = (list, k) => list.reduce((s, r) => s + r[k], 0);

test("both rings add up to every row, in one order, and past six the smallest are Other", () => {
  for (const n of [1, 2, 6, 7, 9]) {
    const some = rows.slice(0, n);
    const parts = slices(some);
    for (const k of ["input", "output"]) assert.equal(sum(parts, k), sum(some, k), `${n} agents: the ${k} ring isn't the whole of today`);
    assert.equal(parts.length, Math.min(n, BIGGEST + 1));
    assert.equal(parts.at(-1).name, n > BIGGEST ? "Other" : `Agent ${n}`);
    assert.deepEqual(ring(parts, "input", 73, 53).map((s) => s.name), ring(parts, "output", 47, 27).map((s) => s.name));
    assert.ok(Math.abs(sum(ring(parts, "output", 47, 27), "share") - 1) < 1e-9);
  }
  assert.deepEqual(ring(slices([row(1, 0, 0)]), "input", 73, 53), [], "nothing used, nothing drawn");
});

test("a colour is the agent's own number's, whoever else is there", () => {
  assert.deepEqual(slices([row(4, 9, 9), row(2, 5, 5)]).map((p) => p.tone), ["tone-4", "tone-2"]);
  assert.deepEqual([tone(0), tone(10), tone(11)], ["tone-0", "tone-10", "tone-1"]);
});

test("hover, focus or a press opens it; Escape and a press elsewhere close it", () => {
  const doc = fakeDoc();
  const on = {};
  doc.createElementNS = (_ns, tag) => doc.createElement(tag);
  doc.addEventListener = (n, fn) => { on[n] = fn; };
  const [box, button, panel] = [doc.createElement("div"), doc.createElement("button"), doc.createElement("div")];
  box.append(button, panel);
  panel.hidden = true;
  createRings({ doc, box, button, panel }).set(rows.slice(0, 7));
  assert.equal(panel.children.length, 0, "nothing is drawn while it's closed");
  box.listeners.pointerenter({ pointerType: "mouse" });
  assert.ok(!panel.hidden && button.attrs["aria-expanded"] === "true");
  const cells = all(byClass(panel, "rings"), (e) => e.tag === "tr").map((tr) => tr.children.map((c) => c.textContent));
  assert.deepEqual(cells[1], ["|Agent 1", "1,000", "90"], "the table is the legend");
  assert.equal(cells.length, 8, "every agent has its own row, the grouped ones too");
  assert.equal(all(panel, (e) => e.tag === "path").length, 14);
  assert.match(find(panel, (e) => e.tag === "title").textContent, /^Agent 1: 1,000 input tokens, \d+%$/);
  box.listeners.pointerleave({ pointerType: "mouse" });
  assert.ok(panel.hidden);
  button.listeners.focus();
  button.listeners.click();
  box.listeners.pointerleave({ pointerType: "mouse" });
  assert.ok(!panel.hidden, "pressed, so it stays");
  on.click({ target: button });
  assert.ok(!panel.hidden);
  on.keydown({ key: "Escape" });
  assert.ok(panel.hidden);
  button.listeners.click();
  on.click({ target: doc.createElement("p") });
  assert.ok(panel.hidden && button.attrs["aria-expanded"] === "false");
  button.listeners.click();
  button.listeners.click();
  assert.ok(panel.hidden, "a second press closes it");
});
