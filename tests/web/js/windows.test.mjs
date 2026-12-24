// An agent's window (commit 17b). Break 8's target. Run by tests/web/test_js.py.
import { test } from "node:test";
import assert from "node:assert/strict";

import { atBottom, createLog, entryNode } from "../../../src/daedalus/web/static/windows.js";

function fakeDoc() {
  const make = (tag) => ({
    tag, className: "", children: [], _text: "",
    insertBefore(kid, before) { kid.parent = this; const i = before ? this.children.indexOf(before) : this.children.length;
      this.children.splice(i, 0, kid); },
    append(...kids) { for (const k of kids) { k.parent = this; this.children.push(k); } },
    replaceWith(other) { const p = this.parent; p.children[p.children.indexOf(this)] = other; other.parent = p; },
    get textContent() { return this._text + this.children.map((c) => c.textContent).join("|"); },
    set textContent(v) { this._text = String(v); },
    set innerHTML(_v) { throw new Error("a transcript line never sets innerHTML"); },
    insertAdjacentHTML() { throw new Error("a transcript line never becomes HTML"); },
  });
  return { createElement: make };
}
const EVIL = "<img src=x onerror=alert(1)>";
const entry = (span, more = {}) => ({ span, id: 1, kind: "write", label: `Editing ${EVIL}`, open: false, outcome: "ok",
  lines: [{ cls: "result", text: `✓ Edited ${EVIL}` }, { cls: "add", text: `+${EVIL}` }], ...more });

test("every line is text: markup stays characters", () => {
  const n = entryNode(fakeDoc(), entry("a"));
  assert.equal(n.textContent, `Editing ${EVIL}|✓ Edited ${EVIL}|+${EVIL}`);
  assert.equal(n.className, "entry act-write");
  assert.deepEqual(n.children.map((c) => c.className), ["did", "ln result", "ln add"]);
  assert.equal(entryNode(fakeDoc(), entry("a", { open: true, outcome: "" })).className, "entry act-write open");
  assert.equal(entryNode(fakeDoc(), entry("a", { outcome: "refused" })).className, "entry act-write bad");
});

function log(pages) {
  const doc = fakeDoc();
  const box = Object.assign(doc.createElement("div"), { scrollHeight: 1000, scrollTop: 0, clientHeight: 300,
    replaceChildren() { this.children = []; } });
  const asked = [];
  const l = createLog({ doc, log: box, fetchEntries: async (agent, at) => { asked.push({ agent, ...at }); return pages.shift(); } });
  return { l, box, asked };
}

test("an action's entry is updated in place, and only what's new is asked for", async () => {
  const { l, box, asked } = log([
    { event: 4, row: 2, entries: [entry("a"), entry("b", { open: true, outcome: "" })] },
    { event: 6, row: 3, entries: [entry("b"), entry("c")] },
  ]);
  await l.open("coder");
  await l.refresh();
  assert.deepEqual(box.children.map((c) => c.className), Array(3).fill("entry act-write"));
  assert.deepEqual(asked, [{ agent: "coder", event: 0, row: 0 }, { agent: "coder", event: 4, row: 2 }]);
});

test("a message sits where it was sent, once, and its answer fills it in", async () => {
  const at = (n) => `2026-12-01T00:00:0${n}Z`;
  const msg = (more) => entry("msg-1", { at: at(2), kind: "ask", label: "you asked Tests", ...more });
  const { l, box } = log([
    { event: 1, row: 1, entries: [entry("a", { at: at(1) }), entry("b", { at: at(3) })], messages: [msg({ open: true })] },
    { event: 2, row: 1, entries: [entry("c", { at: at(4) })], messages: [msg({})] },
  ]);
  await l.open("backend");
  await l.refresh();
  assert.deepEqual(box.children.map((c) => c.className), ["entry act-write", "entry act-ask", "entry act-write", "entry act-write"]);
});

test("the window scrolls itself only when it's already at the bottom", async () => {
  const page = () => ({ event: 1, row: 1, entries: [entry("a")] });
  const { l, box } = log([page(), page(), page()]);
  await l.open("coder");
  box.scrollTop = 100;
  await l.refresh();
  assert.equal(box.scrollTop, 100, "Mohamed was reading back");
  box.scrollTop = 660;
  assert.ok(atBottom(box));
  await l.refresh();
  assert.equal(box.scrollTop, 1000);
});
