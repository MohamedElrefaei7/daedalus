// The Decisions panel (commit 20.0): one card open at a time, and nothing that happens moves him off it. Run by test_js.py.
import { test } from "node:test";
import assert from "node:assert/strict";

import { createDecisions, createPlaces, createStack } from "../../../src/daedalus/web/static/decisions.js";
import { button, click, fakeDoc, find, seen } from "./fakedom.mjs";

function world(ids = ["a", "b", "c"]) {
  const doc = fakeDoc(), box = Object.assign(doc.createElement("div"), { scrollTop: 0 });
  const stack = createStack({ doc, box, empty: "Nothing is waiting for you." });
  const bodies = new Map();
  const entry = (id, more = {}) => {
    if (!bodies.has(id)) {
      const b = doc.createElement("div"), input = doc.createElement("input");
      b.append(`facts of ${id}`, input);
      bodies.set(id, b);
    }
    return { id, small: "Decision", title: `${id}?`, body: bodies.get(id), ...more };
  };
  const set = (...names) => stack.set(names.map((n) => (typeof n === "string" ? entry(n) : n)));
  const node = (id) => find(box, (e) => e.dataset.id === id);
  const opened = () => box.children.filter((n) => n.className === "it open").map((n) => n.dataset.id);
  // each card is 50 high, and the open one 200
  Object.defineProperty(box, "layout", { value: () => { let y = 0; for (const n of box.children) { n.offsetTop = y; y += n.className === "it open" ? 200 : 50; } } });
  set(...ids);
  return { doc, box, stack, set, entry, node, opened };
}

test("the first is open, one at a time, and a closed card is its two lines", () => {
  const w = world();
  w.stack.openFirst();
  assert.deepEqual(w.opened(), ["a"]);
  assert.equal(seen(w.node("b")), "Decision|b?");
  click(w.node("b").children[0]);
  assert.deepEqual(w.opened(), ["b"]);
  assert.match(seen(w.node("b")), /facts of b/);
  click(w.node("b").children[0]);
  assert.deepEqual(w.opened(), []);
  w.set("a", "b", "c", "d");
  assert.deepEqual(w.opened(), [], "he closed it, so nothing opens by itself");
});

test("a new item never closes, moves or clears the card he's reading", () => { // break 3
  const w = world();
  click(w.node("b").children[0]);
  const input = find(w.node("b"), (e) => e.tag === "input"), card = w.node("b");
  input.value = "half an ans";
  input.focus();
  w.box.layout();
  w.box.scrollTop = 20;
  const at = card.offsetTop - w.box.scrollTop;
  const place = w.box.insertBefore.bind(w.box);
  w.box.insertBefore = (...x) => { place(...x); w.box.layout(); };
  w.set("new", "c", "a", "b", "z"); // two new ones, and the orchestrator put the list in another order
  assert.deepEqual(w.opened(), ["b"], "a new item closed the open card");
  assert.deepEqual(w.box.children.map((n) => n.dataset.id), ["new", "c", "a", "b", "z"]);
  assert.equal(card.moves, 0, "the open card was taken out and put back");
  assert.deepEqual([input.value, w.doc.activeElement === input], ["half an ans", true], "a half-typed answer was cleared");
  assert.equal(card.offsetTop - w.box.scrollTop, at, "it moved on the screen");
});

test("answering one opens the next, and never the card that's only there to skim", () => {
  const w = world();
  const skim = w.entry("answered", { last: true });
  w.set("a", "b", "c", skim);
  click(w.node("b").children[0]);
  w.set("a", "c", skim);
  assert.deepEqual(w.opened(), ["c"]);
  w.set("a", skim);
  assert.deepEqual(w.opened(), ["a"], "the last one was answered: back to the first that's left");
  w.set(skim);
  assert.deepEqual(w.opened(), []);
  assert.equal(w.stack.count(), 0);
  assert.match(seen(w.box), /^Nothing is waiting for you\./);
});

test("the window and a plan's page show one list: answered in either, it's answered in both", () => { // 20a's break 7
  const doc = fakeDoc(), sent = [];
  const places = createPlaces((name, args) => sent.push([name, args]));
  const place = (plan) => {
    const box = doc.createElement("div");
    places.add(createDecisions({ doc, box, empty: "Nothing.", scroller: null, act: places.act, openNote() {} }), plan);
    return box;
  };
  const item = (id, plan) => ({ id, plan, kind: "decision", label: "Decision", source: "Asked by Backend", heading: `${id}?`, summary: "s", summary_note: "",
    facts: [`fact ${id}`], short: [`fact ${id}`], more: "", options: ["Exit 1"], buttons: [], field: true });
  const [win, page] = [place(), place(() => "x-v1")];
  places.set({ first: [], items: [item("a", "x-v1"), item("b", "y-v1")], without_you: [] });
  places.setEnabled(true);
  const find1 = (box) => find(box, (e) => e.dataset.id === "a"), body = (box) => find(find1(box), (e) => e.className === "item");
  assert.equal(find(page, (e) => e.dataset.id === "b"), undefined, "another plan's item is on this plan's page");
  assert.equal(seen(body(win)), seen(body(page)), "the page's card isn't the window's");
  click(button(page, "Exit 1"));
  assert.deepEqual(sent, [["answer", { id: "a", text: "Exit 1" }]]);
  assert.ok(button(win, "Exit 1").disabled, "answered on the page, and the window still offers it");
  places.done("a", false, "it's been answered");
  assert.ok(!button(win, "Exit 1").disabled && seen(win).includes("it's been answered"));
  places.set({ first: [], items: [item("b", "y-v1")], without_you: [] });
  assert.deepEqual([find1(win), find1(page)], [undefined, undefined]);
});
