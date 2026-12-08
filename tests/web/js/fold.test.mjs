// One pattern for every panel (commit 16c): a collapsed card shows its title, its one-line summary and its pills,
// and nothing else; sections carry counts; raw data waits behind View source. Run by tests/web/test_js.py with
// `node --test`, only when Node is installed.
import { test } from "node:test";
import assert from "node:assert/strict";

import { card, checklist, collapsedParts, section, viewSource } from "../../../src/daedalus/web/static/fold.js";

function fakeDoc() {
  const all = [];
  const make = (tag) => {
    const e = {
      tag, className: "", children: [], dataset: {}, listeners: {}, hidden: false, type: "", title: "", _text: "",
      append(...kids) { this.children.push(...kids); },
      addEventListener(name, fn) { this.listeners[name] = fn; },
      get textContent() { return this._text + this.children.map((c) => c.textContent).join(""); },
      set textContent(v) { this._text = String(v); this.children = []; },
      set innerHTML(_v) { throw new Error("the fold pattern never sets innerHTML"); },
    };
    all.push(e);
    return e;
  };
  return { createElement: make, all };
}

// Every piece of text a reader sees: own text of each node not inside a hidden one, the chevron left out.
function visibleText(node, out = []) {
  if (node.hidden) return out;
  if (node._text && !node.className.split(" ").includes("chev")) out.push(node._text);
  for (const c of node.children) visibleText(c, out);
  return out;
}

const PLAN = {
  title: "Add div command", summary: "You can divide two numbers from the CLI; dividing by zero says so.",
  pills: ["pending", "2 tasks · 1 new decision"], ref: { kind: "plan", id: "1m9abc" },
};

test("a collapsed card shows its title, summary and pills, and nothing more", async () => {
  const doc = fakeDoc();
  let expanded = 0;
  const c = card(doc, PLAN, (body) => {
    expanded += 1;
    body.append(viewSource(doc, "title: Add div command\ntasks: [...]"));
  });
  assert.deepEqual(visibleText(c.box), collapsedParts(PLAN));
  assert.deepEqual(collapsedParts(PLAN), [PLAN.title, ...PLAN.pills, PLAN.summary]);
  assert.equal(c.box.dataset.refKind, "plan");
  await c.toggle();
  assert.equal(expanded, 1);
  assert.ok(visibleText(c.box).includes("View source"), "opened, the body shows");
  await c.toggle();
  await c.toggle();
  assert.equal(expanded, 1, "the body is built once");
});

test("a title is text: markup in it stays characters", () => {
  const doc = fakeDoc();
  const evil = { title: '<img src=x onerror="alert(1)">', summary: "<b>hi</b>", pills: ["pending"] };
  const c = card(doc, evil, null);
  assert.deepEqual(visibleText(c.box), collapsedParts(evil));
});

test("sections carry a count and open as asked; the checklist marks only what the server says", () => {
  const doc = fakeDoc();
  const s = section(doc, { title: "Pending", count: 2, open: true });
  const r = section(doc, { title: "Rejected (not revised)", count: 0 });
  assert.equal(s.body.hidden, false);
  assert.equal(r.body.hidden, true);
  assert.deepEqual(visibleText(r.box), ["Rejected (not revised)", "0"]);
  r.head.listeners.click();
  assert.equal(r.body.hidden, false);
  const list = checklist(doc, [{ mark: "✓", held: true, text: "No existing tests were removed.", detail: "" },
    { mark: "✗", held: false, text: "Your protected files were changed.", detail: "a.py" }]);
  assert.deepEqual(list.children.map((li) => li.textContent),
    ["✓ No existing tests were removed.", "✗ Your protected files were changed."]);
});
