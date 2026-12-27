// No accept, merge or approve in a button's first second on the screen (commit 23.0). Run by tests/web/test_js.py.
import { afterEach, test } from "node:test";
import assert from "node:assert/strict";

import { READY_MS, steady, watchWith } from "../../../src/daedalus/web/static/careful.js";
import { buildCard } from "../../../src/daedalus/web/static/cards.js";
import { createDecisions } from "../../../src/daedalus/web/static/decisions.js";
import { createItems } from "../../../src/daedalus/web/static/items.js";
import { createQuestions } from "../../../src/daedalus/web/static/questions.js";
import { all, button, fakeDoc } from "./fakedom.mjs";

// The browser's IntersectionObserver: `see` says when a button came into sight, on the page's clock.
class Eye {
  constructor(tell) { this.tell = tell; Eye.on = this; this.watched = []; }
  observe(b) { this.watched.push(b); }
  static see(b, time, isIntersecting = true) {
    assert.ok(Eye.on.watched.includes(b), "nothing watches this button");
    Eye.on.tell([{ target: b, time, isIntersecting }]);
  }
}
const press = (b, at) => b.listeners.click({ isTrusted: true, timeStamp: at, preventDefault() {}, stopPropagation() {} });
afterEach(() => watchWith(undefined));

const item = { id: "a", plan: "", kind: "merge", label: "Ready to merge", heading: "Login is finished", why: "s", made: "", checks: [], wait: "", options: [], field: "", own: null, after: {}, more: [],
  buttons: [{ label: "Merge", name: "wt_merge", args: { slug: "plan-login-v1" } }], words: { more: "More detail" } };

test("a press 0.9 seconds after the button appears does nothing, and one after a second counts", () => { // commit 23.0, break 3
  watchWith(Eye);
  const sent = [], items = createItems(fakeDoc(), (name) => sent.push(name));
  const [{ body }] = items.update([item]);
  items.setEnabled(true);
  const merge = button(body, "Merge");
  press(merge, 99999);
  assert.deepEqual(sent, [], "it was never on the screen, and it took a press");
  Eye.see(merge, 5000);
  assert.ok(merge.classList.contains("fresh"));
  press(merge, 5900);
  assert.deepEqual(sent, [], "a press 0.9 seconds after it appeared was accepted");
  press(merge, 5000 + READY_MS);
  assert.deepEqual(sent, ["wt_merge"]);
});

test("out of sight and back is a new first second", () => {
  watchWith(Eye);
  const sent = [], items = createItems(fakeDoc(), (name) => sent.push(name));
  const [{ body }] = items.update([item]);
  items.setEnabled(true);
  const merge = button(body, "Merge");
  Eye.see(merge, 1000);
  Eye.see(merge, 3000, false);
  Eye.see(merge, 9000);
  press(merge, 9500);
  assert.deepEqual(sent, []);
});

test("a card in the chat and a check-in's answers wait their second too", () => {
  watchWith(Eye);
  const sent = [], doc = fakeDoc();
  const asked = createQuestions(doc, (m) => sent.push(m));
  const box = asked.add({ id: "q", facts: ["f"], panel: "", choices: ["yes", "no"], heading: "h" });
  for (const b of all(box, (e) => e.tag === "button")) {
    Eye.see(b, 100);
    press(b, 1000);
  }
  const card = buildCard(doc, { id: "c", act: "wt_merge", heading: "Merge", facts: [], note: "", control: null, expires_in_s: 9 }, (m) => sent.push(m));
  Eye.see(card.doIt, 100);
  press(card.doIt, 1000);
  assert.deepEqual(sent, []);
  press(card.doIt, 1100);
  assert.equal(sent.length, 1);
});

test("a button the list moved starts its second again, and one that stayed doesn't", () => {
  watchWith(Eye);
  const sent = [], items = createItems(fakeDoc(), (name) => sent.push(name));
  const [{ body }] = items.update([item]);
  items.setEnabled(true);
  const merge = button(body, "Merge");
  let top = 100;
  merge.getBoundingClientRect = () => ({ top, left: 10 });
  const box = { querySelectorAll: () => [merge] };
  Eye.see(merge, -9000); // it's been there a while
  steady(box)();
  press(merge, performance.now());
  assert.equal(sent.length, 1);
  items.done("m", true, "");
  const settle = steady(box);
  top = 160;
  settle();
  press(merge, performance.now() + 500);
  assert.equal(sent.length, 1, "a new item put this button under the pointer, and the press counted");
  press(merge, performance.now() + READY_MS + 5);
  assert.equal(sent.length, 2);
});

test("what he kept can be taken back where he kept it, and later from the list, and it isn't counted as waiting", () => {
  const sent = [], doc = fakeDoc(), box = doc.createElement("div");
  const d = createDecisions({ doc, box, empty: "Nothing.", scroller: null, act: (name, args) => sent.push([name, args]), openNote() {} });
  const row = (n, fresh) => ({ ref: `shared:lessons/${n}.md`, title: n, note: "n", button: "Take it back", open: "Open it", fresh });
  const kept = (...rows) => ({ rows, small: "For you to skim", fresh: "You kept this", heading: `Kept (${rows.filter((r) => !r.fresh).length})` });
  d.set({ items: [], without_you: [], kept: kept(row("new", true), row("old", false)) });
  d.setEnabled(true);
  assert.equal(d.count(), 0);
  assert.deepEqual(box.children.slice(1).map((c) => c.dataset.id), ["kept-shared:lessons/new.md", "kept"]);
  for (const b of all(box, (e) => e.tag === "button" && e._text === "Take it back")) press(b, 1);
  assert.deepEqual(sent, [["takeback", { ref: "shared:lessons/new.md" }], ["takeback", { ref: "shared:lessons/old.md" }]]);
  d.set({ items: [], without_you: [], kept: kept() });
  assert.equal(all(box, (e) => e._text === "Take it back").length, 0);
});
