// The Decisions panel (commit 20.0): one card open at a time, and nothing that happens moves him off it. Run by test_js.py.
import { test } from "node:test";
import assert from "node:assert/strict";

import { HOLD_MS, clearOf, createDecisions, createPlaces, createStack } from "../../../src/daedalus/web/static/decisions.js";
import { all, button, click, fakeDoc, find, seen } from "./fakedom.mjs";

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
  const opened = () => box.children.filter((n) => n.className.split(" ").includes("open")).map((n) => n.dataset.id);
  // each card is 50 high, and the open one 200
  Object.defineProperty(box, "layout", { value: () => { let y = 0; for (const n of box.children) { n.offsetTop = y; y += n.className.split(" ").includes("open") ? 200 : 50; } } });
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
  const item = (id, plan) => ({ id, plan, kind: "decision", label: "Your call", heading: `${id}?`, why: "s", made: "", checks: [], wait: "", same: "", others: "", none: "", buttons: [], after: {},
    options: [{ name: "Exit 1", good: "g", but: "b", extra: "None", why: "", ref: "", basis: "", do: "answer", args: { id, text: "Exit 1" } }], field: "Or", more: [], words: { choose: "Choose this" } });
  const button = (node, name) => find(node, (e) => e.attrs?.["aria-label"] === `Choose this: ${name}`);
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

test("a second quick click never acts on the next item: its buttons don't work for a second", () => { // 22b's break 1
  const doc = fakeDoc(), box = doc.createElement("div"), timers = [], did = [];
  const stack = createStack({ doc, box, empty: "Nothing.", later: (fn, ms) => timers.push([fn, ms]) });
  const card = (id) => {
    const body = doc.createElement("div"), b = doc.createElement("button");
    b._text = `Merge ${id}`;
    b.addEventListener("click", () => did.push(id));
    body.append(b);
    return { id, small: "Merge", title: id, body };
  };
  const [a, b, c] = ["login", "stats", "pow"].map(card);
  stack.set([a, b, c]);
  click(button(box, "Merge login")); // the first is there to be read, so it works at once
  stack.set([b, c]);
  assert.equal(stack.current(), "stats");
  click(button(box, "Merge stats"));
  assert.deepEqual(did, ["login"], "the second click acted on the next item");
  assert.equal(HOLD_MS, 1000);
  assert.deepEqual(timers.map(([, ms]) => ms), [HOLD_MS]);
  stack.set([c]); // settled elsewhere before the second was up: the one after it is held for its own second
  timers[0][0]();
  click(button(box, "Merge pow"));
  assert.deepEqual(did, ["login"], "the last card's second let this one go early");
  timers[1][0]();
  click(button(box, "Merge pow"));
  assert.deepEqual(did, ["login", "pow"]);
  assert.equal(all(box, (e) => e.inert).length, 0);
});

test("the next card's buttons are moved out from under the pointer, by as little as clears them", () => {
  const at = { x: 100, y: 300 }, b = (top, left = 80) => ({ left, right: left + 60, top, bottom: top + 38 });
  assert.equal(clearOf(at, [b(500)]), 0, "nothing's there, so nothing moves");
  assert.equal(clearOf(at, [b(290, 400)]), 0, "a button beside the pointer isn't under it");
  for (const spots of [[b(290)], [b(290), b(340)], [b(250), b(300), b(350)], [b(262)]]) {
    const by = clearOf(at, spots);
    assert.ok(by !== 0 && spots.every((s) => at.y < s.top - by || at.y > s.bottom - by), "a button is still under the pointer");
  }
  assert.ok(clearOf(at, [b(290)], [0, 500]) > 0, "it can't scroll up, so it goes down");
  assert.equal(clearOf(at, [b(290)], [0, 5]), null, "with nowhere to go it says so");
});
