// The list that waits for Mohamed, and what was answered without him (commit 19b). Run by tests/web/test_js.py.
import { test } from "node:test";
import assert from "node:assert/strict";

import { createAnswered, createItems } from "../../../src/daedalus/web/static/items.js";
import { stepNode } from "../../../src/daedalus/web/static/windows.js";
import { button, click, fakeDoc, find, seen } from "./fakedom.mjs";
import { controls } from "../../../src/daedalus/web/static/session.js";

const item = (id, more = {}) => ({ id, kind: "decision", label: "Decision", heading: `${id}?`, summary: "", summary_note: "No summary",
  source: "Asked by Backend", facts: [`Backend (t1) asks: <b>${id}</b>`], short: [`Backend (t1) asks: <b>${id}</b>`], more: "", options: ["Exit 1"], buttons: [], field: true, ...more });

const LONG = ["2 of 2 tasks done", "Each file:\n a | 1\n b | 2\n c | 3"];

test("an open item always shows the summary and the facts, each labelled, and one never replaces the other", () => { // break 4
  const items = createItems(fakeDoc(), () => {});
  const [{ body, small, title }] = items.update([item("a")]);
  assert.deepEqual([small, title], ["Decision. Asked by Backend", "a?"]);
  assert.match(seen(body), /Orchestrator's summary\|No summary/);
  assert.match(seen(body), /From the records\|Backend \(t1\) asks: <b>a<\/b>/, "as text, whole");
  items.update([item("a", { summary: "All tests pass", summary_note: "" })]);
  assert.match(seen(body), /Orchestrator's summary\|All tests pass/);
  assert.match(seen(body), /From the records\|Backend \(t1\) asks: <b>a<\/b>/, "an open card shows the summary without the facts");
});

test("long facts say how much isn't shown, and Show all shows it", () => { // break 5
  const items = createItems(fakeDoc(), () => {});
  const long = item("m", { facts: LONG, short: [LONG[0]], more: "Show all (4 more lines)" });
  const [{ body }] = items.update([long]);
  assert.ok(!seen(body).includes("b | 2"));
  const more = button(body, "Show all (4 more lines)");
  assert.ok(more, "the list doesn't say how much is hidden");
  more.listeners.click({ isTrusted: true });
  assert.ok(seen(body).includes("b | 2") && !button(body, "Show all (4 more lines)"));
  items.update([{ ...long, summary: "a word" }]);
  assert.ok(seen(body).includes("b | 2"), "and it stays open when the item changes");
});

test("an answer names its own item, wherever the list has moved it, on a real click only", () => { // break 6
  const sent = [];
  const items = createItems(fakeDoc(), (name, args) => sent.push([name, args]));
  const [a, b] = items.update([item("a"), item("b")]).map((c) => c.body);
  items.setEnabled(true);
  const press = button(a, "Exit 1").listeners.click; // rendered while a was first
  items.update([item("b"), item("c"), item("a")]);
  press({ isTrusted: true });
  assert.deepEqual(sent.pop(), ["answer", { id: "a", text: "Exit 1" }], "the answer went to another item");
  button(b, "Exit 1").listeners.click({ isTrusted: false });
  const form = find(b, (e) => e.tag === "form");
  form.children[0].value = " Print nothing ";
  form.listeners.submit({ isTrusted: true, preventDefault() {} });
  assert.deepEqual(sent, [["answer", { id: "b", text: "Print nothing" }]]);
});

test("an answer of more than one line, and one that also starts the plan, are read in the field before they're sent", () => {
  const sent = [], opened = [], doc = fakeDoc();
  const items = createItems(doc, (name, args) => sent.push([name, args]), undefined, (ref) => opened.push(ref), (id) => opened.push(id));
  const long = "Exit 1.\nSay why on stderr.", after = { resume: "x-v1", both: "Answer and resume", only: "Only answer", text: "" };
  const [a, b, c] = items.update([item("a", { options: [long, "Exit 1"] }), item("b", { after, saved_as: "Your answer is saved as the decision “B”." }),
    item("c", { plan: "x-v1", plan_text: "Open the plan's page", after: { text: "The plan still waits for “b?”.", open: "b", button: "Open the other question" } })]).map((x) => x.body);
  items.setEnabled(true);
  const field = (n) => find(n, (e) => e.tag === "textarea");
  click(button(a, long));
  assert.deepEqual([sent, field(a).value], [[], long], "it was sent before he saw it whole");
  assert.equal(button(a, "Only answer"), undefined);
  field(a).listeners.keydown({ key: "Enter", shiftKey: true, isTrusted: true, preventDefault() { assert.fail("Shift+Enter is a new line"); } });
  field(a).listeners.keydown({ key: "Enter", isTrusted: true, preventDefault() {} });
  assert.deepEqual(sent.pop(), ["answer", { id: "a", text: long }]);
  click(button(b, "Exit 1"));
  assert.deepEqual([sent, field(b).value], [[], "Exit 1"], "an option started the plan by itself");
  assert.match(seen(b), /saved as the decision “B”/);
  find(b, (e) => e.tag === "form").listeners.submit({ isTrusted: true, preventDefault() {} });
  assert.deepEqual(sent.pop(), ["answer_resume", { id: "b", text: "Exit 1" }], "the plan still has to be resumed from its page");
  items.done("b", true, "");
  click(button(b, "Only answer"));
  assert.deepEqual(sent.pop(), ["answer", { id: "b", text: "Exit 1" }]);
  assert.match(seen(c), /still waits for “b\?”/);
  click(button(c, "Open the other question"));
  assert.deepEqual(opened, ["b"]);
});

test("while an answer is on its way its buttons wait, and a refusal is said on its own card", () => {
  const items = createItems(fakeDoc(), () => {});
  const [a, b] = items.update([item("a"), item("b")]).map((c) => c.body);
  items.setEnabled(true);
  button(a, "Exit 1").listeners.click({ isTrusted: true });
  assert.deepEqual([button(a, "Exit 1").disabled, button(b, "Exit 1").disabled], [true, false]);
  assert.ok(items.done("a", false, "error: main has changed"));
  assert.ok(!button(a, "Exit 1").disabled && seen(a).includes("main has changed") && !seen(b).includes("main has changed"));
  assert.ok(!items.done("gone", true, ""));
});

test("answered without you: the basis opens, a correction is sent, and he can talk while a plan runs", () => {
  const sent = [], opened = [], doc = fakeDoc();
  const answered = createAnswered(doc, { act: (n, a) => sent.push([n, a]), openNote: (r) => opened.push(r) });
  answered.setEnabled(true);
  const [{ body: box, title, last }] = answered.update([{ id: "q", label: "Fact", question: "Which file?", answer: "src/a.py", basis: "It rests on [[x]]", ref: "alpha:x.md", corrected: "", corrected_ref: null }]);
  assert.deepEqual([title, last, answered.update([]).length], ["Answered without you (1)", true, 0]);
  answered.update([{ id: "q", label: "Fact", question: "Which file?", answer: "src/a.py", basis: "It rests on [[x]]", ref: "alpha:x.md", corrected: "", corrected_ref: null }]);
  button(box, "It rests on [[x]]").listeners.click({ isTrusted: true });
  const form = find(box, (e) => e.tag === "form");
  assert.ok(form.hidden);
  button(box, "Correct this").listeners.click({ isTrusted: true });
  assert.ok(!form.hidden);
  form.children[0].value = "src/b.py";
  form.listeners.submit({ isTrusted: true, preventDefault() {} });
  assert.deepEqual([opened, sent], [["alpha:x.md"], [["correct", { id: "q", text: "src/b.py" }]]]);
  assert.deepEqual([controls({ role: "live", ended: false, busy: true, talk: true }).send, controls({ role: "live", ended: false, busy: true }).send], [true, false]);
  assert.ok(!controls({ role: "live", ended: false, busy: true, talk: true }).actions);
});

test("Claude's suggestion is labelled as its own, and a check-in gets exactly its choices, by its id", () => {
  const sent = [], answers = [], doc = fakeDoc();
  const items = createItems(doc, (name, args) => sent.push([name, args]), (id, answer) => answers.push([id, answer]));
  items.setEnabled(true);
  const [a, c] = items.update([
    item("a", { claude: "<b>Exit 1</b>", buttons: [{ label: "Use Claude's answer", name: "answer", args: { id: "a", text: "Exit 1" } }] }),
    item("c", { field: false, options: [], confirm: { id: "p7", panel: "checkin", choices: ["c", "r", "s"] } })]).map((x) => x.body);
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
  const e = { span: "note-n1", id: 0, at: "2026-12-24T10:00:00.000Z", kind: "write", label: "Wrote rows", verb: "Wrote", rest: "rows", open: false, outcome: "",
    undo: "n1", ref: "alpha:concepts/rows.md", lines: [{ cls: "result", text: "Not checked by you" }] };
  const node = stepNode(doc, e, { onUndo: (id) => undone.push(id), onNote: (r) => opened.push(r) });
  button(node, "Undo").listeners.click({ isTrusted: false });
  button(node, "Undo").listeners.click({ isTrusted: true });
  button(node, "Open").listeners.click({ isTrusted: true });
  assert.deepEqual([undone, opened], [["n1"], ["alpha:concepts/rows.md"]]);
  assert.equal(button(stepNode(doc, { ...e, undo: null }, { onUndo() {} }), "Undo"), undefined);
});
