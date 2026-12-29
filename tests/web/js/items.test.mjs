// The list that waits for Mohamed, and what was answered without him (commit 19b). Run by tests/web/test_js.py.
import { test } from "node:test";
import assert from "node:assert/strict";

import { createAnswered, createItems, createSwitch } from "../../../src/daedalus/web/static/items.js";
import { stepNode } from "../../../src/daedalus/web/static/windows.js";
import { all, button as named, byClass, click, fakeDoc, find, seen } from "./fakedom.mjs";
import { controls } from "../../../src/daedalus/web/static/session.js";

// an option is chosen with the button under it
const one = (node, name) => find(node, (e) => e.className?.startsWith("cmp-one") && find(e, (h) => h.tag === "h4")?.textContent === name);
const button = (node, name) => named(node, name) || (one(node, name) && named(one(node, name), "Choose this"));

const WORDS = { more: "More detail", get: "You get", give_up: "You give up", extra: "Extra work", choose: "Choose this", suggested: "I'd pick this", open: "Open it", claude: "What Claude suggests", send: "Send",
  mine: "Yes, that's my answer", moment: "One moment…" };
const option = (id, name, more = {}) => ({ name, good: "It's easy to spot", but: "It's one more thing to know", extra: "None", why: "", ref: "", basis: "", do: "answer", args: { id, text: name }, ...more });
const item = (id, more = {}) => ({ id, kind: "decision", label: "Your call", heading: `${id}?`, why: "Backend can't go on.", made: "", checks: [], options: [option(id, "Exit 1")],
  others: "", none: "", same: "", talk: { said: [], mine: false }, field: "Ask about this, or say what you want instead", wait: "Only Backend waits.", buttons: [], claude: "", claude_note: "", after: {}, words: WORDS,
  more: [{ title: "Who asked, in their words", lines: [`Backend (t1) asks: <b>${id}</b>`] }], ...more });

test("an open card says why, what each answer costs and who waits, and the records are one press away, whole", () => { // break 4
  const items = createItems(fakeDoc(), () => {});
  const [{ body, small, title }] = items.update([item("a", { checks: [{ ok: false, text: "2 tests changed" }] })]);
  assert.deepEqual([small, title], ["Your call", "a?"]);
  assert.match(seen(body), /^Backend can't go on\.\|2 tests changed\|Exit 1\|You get\|It's easy to spot\|You give up\|It's one more thing to know\|Extra work\|None\|Choose this\|Send\|Only Backend waits\./);
  const more = byClass(body, "more");
  assert.ok(!more.open, "the records are open before he asks for them");
  assert.match(more.textContent, /More detail\|?.*Backend \(t1\) asks: <b>a<\/b>/s, "as text, whole");
  more.open = true;
  items.update([item("a", { why: "Another reason", made: "Written from the records", more: [{ title: "From the records", lines: ["Each file:\n a | 1\n b | 2"] }] })]);
  assert.ok(more.open && byClass(body, "more") === more, "an update closed what he was reading");
  assert.match(seen(body), /Another reason\|Written from the records/, "the page doesn't say who wrote it");
  assert.match(more.textContent, /b \| 2/);
});

test("every plain field of a decision is text: markup stays characters", () => { // 23d's break 8; fakedom throws on any HTML
  for (const evil of ["<script>alert(1)</script>", '<img src=x onerror="alert(1)">']) {
    const items = createItems(fakeDoc(), () => {});
    const [{ body, small, title }] = items.update([item("a", { label: evil, heading: evil, why: evil, made: evil, wait: evil, field: evil, claude: evil, claude_note: evil,
      checks: [{ ok: true, text: evil }], options: [option("a", evil, { good: evil, but: evil, extra: evil, why: evil, basis: evil })], others: evil, none: evil, same: evil,
      talk: { said: [{ who: evil, his: true, text: evil }], mine: false }, buttons: [{ label: evil, do: "answer", args: { id: "a" } }],
      more: [{ title: evil, lines: [evil] }] })]);
    assert.deepEqual([small, title], [evil, evil]);
    assert.equal(all(body, (e) => ["script", "img"].includes(e.tag)).length, 0);
    byClass(body, "more").open = true;
    assert.equal(seen(body).split(evil).length - 1, 20, "a plain field isn't shown as its characters");
  }
});

test("only an option with a reason he can check is one it would pick, and what it rests on opens", () => {
  const opened = [], items = createItems(fakeDoc(), () => {}, undefined, null, null, (ref) => opened.push(ref));
  const [{ body }] = items.update([item("a", { options: [option("a", "Exit 1"), option("a", "Print nothing", { why: "You chose it for the reader", ref: "[[quiet]]" })] })]);
  assert.equal(all(body, (e) => e.tag === "em").length, 1);
  assert.match(seen(body), /I'd pick this\|Print nothing\|You chose it for the reader\|Open it/);
  click(button(body, "Open it"));
  assert.deepEqual(opened, ["[[quiet]]"]);
});

test("what he writes under a decision is a question or an answer: the server says which, and the card stays", () => { // 25c's break 1
  const sent = [], items = createItems(fakeDoc(), (name, args) => sent.push([name, args]));
  const [{ body }] = items.update([item("f", { options: [option("f", "Two pieces", { do: "rework", args: { id: "f", option: 1 } })] })]);
  items.setEnabled(true);
  click(button(body, "Two pieces"));
  items.done("f", false, "no");
  const form = find(body, (e) => e.tag === "form");
  form.children[0].value = "What does that mean?";
  form.listeners.submit({ isTrusted: true, preventDefault() {} });
  assert.deepEqual(sent, [["rework", { id: "f", option: 1 }], ["about", { id: "f", text: "What does that mean?" }]]);
  assert.match(seen(body), /One moment…/);
  items.done("f", true, "");
  assert.equal(form.children[0].value, "", "his words are still in the field after they were sent");
  assert.equal(button(body, "Yes, that's my answer"), undefined);
  items.update([item("f", { talk: { said: [{ who: "You", his: true, text: "Two, maybe" }, { who: "The orchestrator", his: false, text: "Is that your answer?" }], mine: true } })]);
  assert.match(seen(body), /You\| \|Two, maybe\|The orchestrator\| \|Is that your answer\?/);
  click(button(body, "Yes, that's my answer"));
  assert.deepEqual(sent.pop(), ["settle", { id: "f" }]);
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
  assert.deepEqual(sent, [["about", { id: "b", text: "Print nothing" }]]);
});

test("choosing lets the plan go on too, and what's still needed is one press away", () => {
  const sent = [], opened = [];
  const items = createItems(fakeDoc(), (name, args) => sent.push([name, args]), undefined, (ref) => opened.push(ref), (id) => opened.push(id));
  const [b, c] = items.update([item("b", { after: { resume: "x-v1", text: "Once you choose, the work goes on by itself." } }),
    item("c", { plan: "x-v1", plan_text: "Open the plan's page", after: { text: "The plan still waits for “b?”.", open: "b", button: "Open the other question" } })]).map((x) => x.body);
  items.setEnabled(true);
  click(button(b, "Exit 1"));
  assert.deepEqual(sent.pop(), ["answer_resume", { id: "b", text: "Exit 1" }], "the plan still has to be resumed from its page");
  assert.match(seen(c), /still waits for “b\?”/);
  click(button(c, "Open the other question"));
  assert.deepEqual(opened, ["b"]);
  click(button(c, "Exit 1"));
  assert.deepEqual(sent.pop(), ["answer", { id: "c", text: "Exit 1" }]);
});

test("his switch sends his own change of it, and nothing else does", () => { // 25c's break 5, on the page
  const sent = [], s = createSwitch(fakeDoc(), (name, args) => sent.push([name, args]));
  const words = { label: "When only the way of working changes", handle: "Handle it, then tell me", ask: "Ask me first", now: "handle" };
  s.update(words);
  s.setEnabled(true);
  const pick = s.box.children[1];
  assert.deepEqual([seen(s.box), pick.value, sent], ["When only the way of working changes|Handle it, then tell me|Ask me first", "handle", []]);
  pick.value = "ask";
  pick.listeners.change({ isTrusted: false });
  assert.deepEqual(sent, []);
  pick.listeners.change({ isTrusted: true });
  assert.deepEqual(sent, [["ways", { value: "ask" }]]);
  s.update(null);
  assert.ok(s.box.hidden, "it shows on a plan's page, where it isn't his whole list");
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
  const box = answered.body;
  assert.equal(answered.update([{ id: "q", label: "Fact", question: "Which file?", answer: "src/a.py", basis: "It rests on [[x]]", ref: "alpha:x.md", corrected: "", corrected_ref: null }]), 1);
  assert.equal(button(box, "Got it"), undefined, "a plan's page keeps every answer it was given");
  assert.equal(answered.update([]), 0);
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
    item("c", { field: "", options: [], confirm: { id: "p7", panel: "checkin", choices: ["c", "r", "s"] } })]).map((x) => x.body);
  assert.match(a.textContent, /What Claude suggests\|?<b>Exit 1<\/b>/);
  assert.ok(!byClass(a, "more").textContent.includes("Exit 1"), "beside the records, not in them");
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
