// The open questions (commit 18c): several at once, each answered by its own id. Run by tests/web/test_js.py.
import { test } from "node:test";
import assert from "node:assert/strict";

import { createQuestions } from "../../../src/daedalus/web/static/questions.js";
import { choiceButtons, safeAnswer } from "../../../src/daedalus/web/static/runs.js";

function fakeDoc() {
  const all = [];
  return { all, createElement(tag) {
    const e = { tag, className: "", children: [], listeners: {}, disabled: false, value: "", _text: "", gone: false,
      append(...kids) { this.children.push(...kids); },
      remove() { this.gone = true; },
      addEventListener(n, fn) { this.listeners[n] = fn; },
      set textContent(v) { this._text = String(v); }, get textContent() { return this._text; },
      set innerHTML(_v) { throw new Error("a question never sets innerHTML"); } };
    all.push(e);
    return e;
  } };
}
const checkin = (id, who) => ({ id, prompt: "?", choices: ["c", "r", "s"], panel: "checkin", heading: `${who} asks`,
  facts: ["<b>x</b>"], task: id });
const press = (box, label, isTrusted = true) => {
  const row = box.children.at(-1);
  row.children.find((b) => b._text === label).listeners.click({ isTrusted });
};

test("two questions open at once: each box answers only its own (break 5)", () => {
  const sent = [];
  const q = createQuestions(fakeDoc(), (m) => sent.push(m));
  const one = q.add(checkin("a1", "Backend"));
  const two = q.add(checkin("b2", "Tests"));
  assert.equal(q.count(), 2);
  assert.ok(!one.gone, "the first stays open");
  press(one, "Stop");
  press(two, "Continue");
  press(two, "Continue", false); // not a real click
  assert.deepEqual(sent.map((m) => [m.id, m.answer]), [["a1", "s"], ["b2", "c"]]);
  q.close("a1");
  assert.deepEqual([one.gone, two.gone, q.count()], [true, false, 1]);
});

test("a question's options, and an answer in his own words", () => {
  const sent = [];
  const q = createQuestions(fakeDoc(), (m) => sent.push(m));
  assert.deepEqual(choiceButtons("question", ["1", "2", "own"]).map((b) => b.label), ["1", "2", "Answer in my own words"]);
  const box = q.add({ id: "f", prompt: "", choices: [], panel: "answer", heading: "Your answer", facts: [] });
  box.children.at(-1).children[0].value = "use SQLite";
  press(box, "OK");
  assert.deepEqual(sent, [{ type: "confirm_response", id: "f", answer: "use SQLite" }]);
  q.setEnabled(false);
  assert.ok(box.children.at(-1).children.every((c) => c.disabled));
});

test("Escape says no to one question, never to the other agents", () => {
  assert.equal(safeAnswer(["c", "r", "s"]), "s");
  assert.equal(safeAnswer(["y", "n"]), "n");
  assert.equal(safeAnswer(["1", "2", "own"]), null);
});
