// Highlight-to-ask (commit 16d): the nearest common reference container, and Ask only fills the input. Run by
// tests/web/test_js.py with `node --test`, only when Node is installed.
import { test } from "node:test";
import assert from "node:assert/strict";
import { fakeDoc } from "./fakedom.mjs";

import { chipLabel, commonContainer, createAsk, createChip, fillAsk, quoteBlock, refOf, sayMessage } from "../../../src/daedalus/web/static/ask.js";

// A tiny tree: nodes with a parent and a dataset.
function node(parent, ref) {
  const n = { parentNode: parent, dataset: {} };
  if (ref) Object.assign(n.dataset, { refKind: ref[0], refId: ref[1], refTitle: ref[2] });
  return n;
}

const tab = node(null);
const planA = node(tab, ["plan", "p1", "Add div command"]);
const taskA1 = node(planA, ["task", "p1/t1", "Add a div subcommand"]);
const textA1 = node(taskA1);
const textA = node(planA);
const planB = node(tab, ["plan", "p2", "Multiply"]);
const textB = node(planB);
const message = node(null, ["message", "m3", "DeepSeek's reply"]);
const textM = node(message);

test("a selection inside one container takes it; across containers, their nearest common one; else none", () => {
  assert.equal(commonContainer(textA1, textA1), taskA1);
  assert.equal(commonContainer(textA1, textA), planA, "a task and its plan: the plan");
  assert.equal(commonContainer(textA, textB), null, "two plans have no common container: no Ask");
  assert.equal(commonContainer(textB, textA), null);
  assert.equal(commonContainer(textM, textA), null);
  assert.deepEqual(refOf(planA), { kind: "plan", id: "p1", title: "Add div command" });
  assert.equal(refOf(null), null);
});

test("★ Ask attaches the quote as one line above the message box, and leaves the box to what he types", () => {
  const sent = [];
  const doc = fakeDoc();
  const [chip, line, whole, input] = ["details", "span", "div", "textarea"].map((t) => doc.createElement(t));
  const composer = createChip({ chip, line, whole, input });
  input.focus = () => { input.focused = true; };
  input.requestSubmit = () => sent.push("submit");
  const ref = refOf(planA);
  fillAsk(composer, "the CLI parses each operand as an int\nso non-numbers fail", ref);
  assert.equal(input.value, "", "the quote is in the field, in front of what he types");
  assert.equal(line.textContent, "plan · Add div command: “the CLI parses each operand as an int so non-numbers fail”");
  assert.equal(whole.textContent, "the CLI parses each operand as an int\nso non-numbers fail");
  assert.deepEqual([chip.hidden, chip.open, composer.ref, input.focused], [false, false, ref, true]);
  assert.deepEqual(sent, [], "Ask never sends");
  composer.input.value = "what about floats?";
  fillAsk(composer, "ints", ref);
  assert.equal(input.value, "what about floats?", "what's typed stays");
  assert.deepEqual(sayMessage(input.value, composer.ref, composer.quote),
    { type: "say", text: "> ints\n\nwhat about floats?", ref: { kind: "plan", id: "p1", title: "Add div command" } });
  fillAsk(composer, "a long quote\n".repeat(400), ref);
  assert.equal(input.value, "what about floats?", "a long quote takes the field");
  assert.ok(line.textContent.length < 260 && !line.textContent.includes("\n"), "the chip isn't one line");
  chip.open = true;
  composer.setRef(null);
  assert.deepEqual([chip.hidden, composer.quote, whole.textContent], [true, "", ""], "the quote stays after its source is taken out");
  assert.equal(chipLabel(ref), "plan · Add div command");
  assert.deepEqual(sent, []);
  assert.equal(quoteBlock("x".repeat(3000)).length, 2002);
  assert.deepEqual(sayMessage("why?", ref), { type: "say", text: "why?", ref: { kind: "plan", id: "p1", title: "Add div command" } });
  assert.deepEqual(sayMessage("why?", null), { type: "say", text: "why?" });
});

function asking(can = true) {
  const at = { sent: [], opened: [], placed: null, selection: null };
  const doc = { listeners: {}, addEventListener(n, fn) { this.listeners[n] = fn; }, getSelection: () => at.selection };
  at.button = { hidden: true, listeners: {}, addEventListener(n, fn) { this.listeners[n] = fn; } };
  at.composer = { input: { value: "", focus() { at.focused = true; } }, ref: null, setRef(r, q) { this.ref = r; this.quote = q; },
    send(m) { at.sent.push(m); }, submit() { at.sent.push("submit"); }, form: { requestSubmit() { at.sent.push("requestSubmit"); } } };
  createAsk({ doc, win: { innerWidth: 800, innerHeight: 600 }, button: at.button, composer: at.composer, can: () => can,
    open: async () => at.opened.push("orchestrator"), host: () => ({ append() {} }), place: (...p) => { at.placed = p; } });
  at.down = (detail) => doc.listeners.mousedown({ detail });
  at.key = () => doc.listeners.keydown({});
  at.select = (a, b, text) => {
    at.selection = { isCollapsed: !text, toString: () => text, anchorNode: a, focusNode: b, rangeCount: 1, removeAllRanges() { at.selection = null; },
      getRangeAt: () => ({ getBoundingClientRect: () => ({ right: 5000, bottom: 40 }) }) };
    doc.listeners.selectionchange();
  };
  return at;
}

test("Ask on the workspace opens the orchestrator's window with the quote and its source, and never sends", async () => {
  const p = asking();
  p.select(textA1, textA, "a div subcommand");
  assert.equal(p.button.hidden, false);
  assert.deepEqual(p.placed, [728, 44], "kept on the screen");
  await p.button.listeners.click({ isTrusted: true });
  assert.deepEqual(p.opened, ["orchestrator"]);
  assert.equal(p.composer.quote, "> a div subcommand");
  assert.equal(p.composer.ref.id, "p1");
  assert.equal(p.focused, true);
  assert.equal(p.button.hidden, true);
  assert.deepEqual(p.sent, [], "Ask sent the message by itself");
});

test("no Ask across two plans, with nothing selected, or in a tab without the session", () => {
  const p = asking();
  p.select(textA, textB, "both");
  assert.equal(p.button.hidden, true);
  p.select(textA, textA, "one");
  assert.equal(p.button.hidden, false);
  p.select(textA, textA, "");
  assert.equal(p.button.hidden, true);
  const other = asking(false);
  other.select(textA, textA, "one");
  assert.equal(other.button.hidden, true);
});

test("a double-click marks a word, and no Ask floats up; a selection he drags or makes longer has one (commit 26.0)", () => {
  const p = asking();
  p.down(2);
  p.select(textA, textA, "command");
  assert.equal(p.button.hidden, true, "Ask floats up after a double-click");
  p.key();
  p.select(textA, textA, "command that");
  assert.equal(p.button.hidden, false);
  p.down(1);
  p.select(textA, textA, "div command");
  assert.equal(p.button.hidden, false);
  p.down(3);
  p.select(textA, textA, "a whole paragraph");
  assert.equal(p.button.hidden, false);
});
