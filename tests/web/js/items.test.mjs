// The list that waits for Mohamed, and what was answered without him (commit 19b). Run by tests/web/test_js.py.
import { test } from "node:test";
import assert from "node:assert/strict";

import { createAnswered, createItems } from "../../../src/daedalus/web/static/items.js";
import { entryNode } from "../../../src/daedalus/web/static/windows.js";
import { controls } from "../../../src/daedalus/web/static/session.js";

function fakeDoc() {
  const doc = { activeElement: null, createElement(tag) {
    const e = { tag, className: "", children: [], listeners: {}, disabled: false, hidden: false, value: "", _text: "", parent: null,
      append(...kids) { for (const k of kids) { k.remove(); k.parent = this; this.children.push(k); } },
      replaceChildren(...kids) { for (const c of this.children) c.parent = null; this.children = []; this.append(...kids); },
      remove() { if (this.parent) this.parent.children = this.parent.children.filter((c) => c !== this); this.parent = null; },
      setAttribute() {}, focus() { doc.activeElement = this; },
      addEventListener(n, fn) { this.listeners[n] = fn; },
      set textContent(v) { this._text = String(v); }, get textContent() { return this._text + this.children.map((c) => c.textContent).join("|"); },
      set innerHTML(_v) { throw new Error("an item never sets innerHTML"); } };
    return e;
  } };
  return doc;
}
const find = (n, ok) => (ok(n) ? n : n.children.map((c) => find(c, ok)).find(Boolean));
const button = (n, label) => find(n, (e) => e.tag === "button" && e._text === label);
const item = (id, more = {}) => ({ id, kind: "decision", label: "Decision", heading: `${id}?`, summary: "", summary_note: "No summary",
  facts: [`Backend (t1) asks: <b>${id}</b>`], options: ["Exit 1"], buttons: [], field: true, ...more });

test("the summary and the facts are both shown, each labelled, and one never replaces the other", () => {
  const doc = fakeDoc(), box = doc.createElement("div");
  const items = createItems(doc, box, () => {});
  items.update([item("a")]);
  assert.match(box.textContent, /The orchestrator's summary\|No summary/);
  assert.match(box.textContent, /From the records\|Backend \(t1\) asks: <b>a<\/b>/, "as text, whole");
  items.update([item("a", { summary: "All tests pass", summary_note: "" })]);
  assert.match(box.textContent, /The orchestrator's summary\|All tests pass/);
  assert.match(box.textContent, /From the records\|Backend \(t1\) asks: <b>a<\/b>/);
});

test("an answer names its own item, on a real click only", () => {
  const sent = [], doc = fakeDoc(), box = doc.createElement("div");
  const items = createItems(doc, box, (name, args) => sent.push([name, args]));
  items.update([item("a"), item("b")]);
  items.setEnabled(true);
  const [a, b] = box.children;
  button(b, "Exit 1").listeners.click({ isTrusted: true });
  button(a, "Exit 1").listeners.click({ isTrusted: false });
  const form = find(a, (e) => e.tag === "form");
  form.children[0].value = " Print nothing ";
  form.listeners.submit({ isTrusted: true, preventDefault() {} });
  assert.deepEqual(sent, [["answer", { id: "b", text: "Exit 1" }], ["answer", { id: "a", text: "Print nothing" }]]);
});

test("a change to the list keeps what he's typing, and takes the server's order", () => {
  const doc = fakeDoc(), box = doc.createElement("div");
  const items = createItems(doc, box, () => {});
  items.update([item("a"), item("b")]);
  const input = find(box.children[0], (e) => e.tag === "input");
  input.value = "half an ans";
  input.focus();
  items.update([item("b"), item("a", { summary: "now it has one" }), item("c")]);
  assert.deepEqual(box.children.map((c) => c.children[1]._text), ["b?", "a?", "c?"]);
  assert.equal(find(box.children[1], (e) => e.tag === "input"), input, "the same field");
  assert.deepEqual([input.value, doc.activeElement === input, items.count()], ["half an ans", true, 3]);
  items.update([item("c")]);
  assert.equal(items.count(), 1);
});

test("answered without you: the basis opens, a correction is sent, and he can talk while a plan runs", () => {
  const sent = [], opened = [], doc = fakeDoc(), box = doc.createElement("div");
  const answered = createAnswered(doc, box, { act: (n, a) => sent.push([n, a]), openNote: (r) => opened.push(r) });
  answered.setEnabled(true);
  answered.update([{ id: "q", label: "Fact", question: "Which file?", answer: "src/a.py", basis: "It rests on [[x]]", ref: "alpha:x.md", corrected: "", corrected_ref: null }]);
  button(box, "It rests on [[x]]").listeners.click({});
  const form = find(box, (e) => e.tag === "form");
  assert.ok(form.hidden);
  button(box, "Correct this").listeners.click({});
  assert.ok(!form.hidden);
  form.children[0].value = "src/b.py";
  form.listeners.submit({ isTrusted: true, preventDefault() {} });
  assert.deepEqual([opened, sent], [["alpha:x.md"], [["correct", { id: "q", text: "src/b.py" }]]]);
  assert.deepEqual([controls({ role: "live", ended: false, busy: true, talk: true }).send, controls({ role: "live", ended: false, busy: true }).send], [true, false]);
  assert.ok(!controls({ role: "live", ended: false, busy: true, talk: true }).actions);
});

test("Claude's suggestion is labelled as its own, and a check-in gets exactly its choices, by its id", () => {
  const sent = [], answers = [], doc = fakeDoc(), box = doc.createElement("div");
  const items = createItems(doc, box, (name, args) => sent.push([name, args]), (id, answer) => answers.push([id, answer]));
  items.setEnabled(true);
  items.update([
    item("a", { claude: "<b>Exit 1</b>", buttons: [{ label: "Use Claude's answer", name: "answer", args: { id: "a", text: "Exit 1" } }] }),
    item("c", { field: false, options: [], confirm: { id: "p7", panel: "checkin", choices: ["c", "r", "s"] } })]);
  const [a, c] = box.children;
  assert.match(a.textContent, /Claude suggests\|<b>Exit 1<\/b>/);
  assert.match(a.textContent, /From the records\|Backend/, "beside the facts, not in them");
  button(a, "Use Claude's answer").listeners.click({ isTrusted: true });
  button(c, "Stop").listeners.click({ isTrusted: false });
  button(c, "Redirect").listeners.click({ isTrusted: true });
  assert.deepEqual([sent, answers], [[["answer", { id: "a", text: "Exit 1" }]], [["p7", "r"]]]);
  assert.equal(find(c, (e) => e.tag === "form"), undefined, "no field: a check-in has only its choices");
});

test("a note an agent wrote has Undo in its window, on a real click only", () => {
  const undone = [], opened = [], doc = fakeDoc();
  const e = { span: "note-n1", id: 0, at: "2026-12-24T10:00:00.000Z", kind: "write", label: "Wrote rows", open: false, outcome: "",
    undo: "n1", ref: "alpha:concepts/rows.md", lines: [{ cls: "result", text: "Not checked by you" }] };
  const node = entryNode(doc, e, { onUndo: (id) => undone.push(id), onNote: (r) => opened.push(r) });
  button(node, "Undo").listeners.click({ isTrusted: false });
  button(node, "Undo").listeners.click({ isTrusted: true });
  button(node, "Open").listeners.click({ isTrusted: true });
  assert.deepEqual([undone, opened], [["n1"], ["alpha:concepts/rows.md"]]);
  assert.equal(button(entryNode(doc, { ...e, undo: null }, { onUndo() {} }), "Undo"), undefined);
});
