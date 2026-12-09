// Highlight-to-ask (commit 16d): the nearest common reference container, and Ask only fills the input. Run by
// tests/web/test_js.py with `node --test`, only when Node is installed.
import { test } from "node:test";
import assert from "node:assert/strict";

import { commonContainer, fillAsk, quoteBlock, refOf, sayMessage } from "../../../src/daedalus/web/static/ask.js";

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

test("Ask only fills the input: the quote, the chip, the focus, and nothing sent", () => {
  const sent = [];
  const composer = {
    input: { value: "", focused: false, focus() { this.focused = true; } },
    ref: null,
    setRef(r) { this.ref = r; },
    send(m) { sent.push(m); },
    submit() { sent.push("submit"); },
  };
  const ref = refOf(planA);
  fillAsk(composer, "the CLI parses each operand as an int\nso non-numbers fail", ref);
  assert.equal(composer.input.value, "> the CLI parses each operand as an int\n> so non-numbers fail\n\n");
  assert.deepEqual(composer.ref, ref);
  assert.equal(composer.input.focused, true);
  assert.deepEqual(sent, [], "Ask never sends");
  composer.input.value = "what about floats?";
  fillAsk(composer, "ints", ref);
  assert.equal(composer.input.value, "> ints\n\nwhat about floats?", "what's typed stays, after the quote");
  assert.deepEqual(sent, []);
  assert.equal(quoteBlock("x".repeat(3000)).length, 2002);
  assert.deepEqual(sayMessage("why?", ref), { type: "say", text: "why?", ref: { kind: "plan", id: "p1", title: "Add div command" } });
  assert.deepEqual(sayMessage("why?", null), { type: "say", text: "why?" });
});

test("a reference survives a reload and a take-over: each message keeps the server's id", async () => {
  const { stampMessage } = await import("../../../src/daedalus/web/static/ask.js");
  const transcript = [{ type: "said", id: "m-1", text: "hi" }, { type: "message_done", id: "m-2" },
    { type: "said", id: "m-3", text: "and this?" }, { type: "message_done", id: "m-4" }];
  const load = (msgs) => msgs.map((m) => stampMessage({ dataset: {} }, m, "t").dataset.refId);
  const first = load(transcript);
  assert.deepEqual(first, ["m-1", "m-2", "m-3", "m-4"], "the server's ids, never the page's own count");
  assert.deepEqual(load(transcript), first, "a reload replays the same ids");
  assert.deepEqual(load(transcript.slice(2)), first.slice(2), "a take-over that replays only the later ones too");
  const box = stampMessage({ dataset: {} }, { id: "" }, "t");
  assert.equal(box.dataset.refKind, undefined, "a reply with no text is no reference");
});
