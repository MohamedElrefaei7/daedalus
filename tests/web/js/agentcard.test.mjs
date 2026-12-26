// An agent's card: its errors, and Fix, which only a real click presses. Run by test_js.py.
import { test } from "node:test";
import assert from "node:assert/strict";

import { createAgentCard } from "../../../src/daedalus/web/static/agentcard.js";
import { button, click, fakeDoc } from "./fakedom.mjs";

const AGENT = { name: "Backend", specialty: "", doing: "Nothing to do right now", state: "Idle", tone: "dim", lint: { text: "Lint: 1 error", lines: ["src/a.py, line 1: F401 <b>x</b>"], fix: "Fix", check: "", merge: "", item: "" } };

function card(a = AGENT) {
  const pressed = [];
  const c = createAgentCard(fakeDoc(), { open: () => pressed.push("open"), fix: () => pressed.push("fix"),
    check: () => pressed.push("check"), openItem: (id) => pressed.push(`item ${id}`) });
  c.update(a);
  return { c, pressed };
}

test("Fix is his click, and never a script's or a tab's without the session", () => {
  const { c, pressed } = card();
  const b = button(c.box, "Fix");
  click(b, false);
  assert.deepEqual(pressed, [], "a script pressed it");
  c.setEnabled(false);
  click(b);
  assert.deepEqual(pressed, [], "a tab without the session pressed it");
  c.setEnabled(true);
  click(b);
  assert.deepEqual(pressed, ["fix"]);
});

test("Check now is his click too, and one press is enough until the look is over", () => {
  const { c, pressed } = card({ ...AGENT, lint: { text: "Lint: not checked", lines: ["Its environment isn't built."], fix: "", check: "Check now", merge: "", item: "" } });
  const b = button(c.box, "Check now");
  click(b, false);
  assert.deepEqual(pressed, [], "a script pressed it");
  click(b);
  click(b);
  assert.deepEqual(pressed, ["check"], "it was asked for twice");
  c.free();
  click(b);
  assert.deepEqual(pressed, ["check", "check"]);
});

test("a fix that waits to be merged is a link to its item, never a merge", () => {
  const { c, pressed } = card({ ...AGENT, lint: { ...AGENT.lint, fix: "", merge: "Its last fix waits for you to merge it", item: "i7" } });
  assert.ok(c.box.children[1].children[1].hidden, "Fix is offered while its last one waits");
  click(button(c.box, "Its last fix waits for you to merge it"));
  assert.deepEqual(pressed, ["item i7"]);
});

test("its errors open behind the count, as text, and a new look leaves them as he had them", () => {
  const { c } = card();
  const list = c.box.children[3], count = button(c.box, "Lint: 1 error");
  assert.equal(list.hidden, true);
  click(count);
  assert.equal(list.hidden, false);
  assert.equal(list.children[0].textContent, AGENT.lint.lines[0]);
  c.update({ ...AGENT, lint: { text: "Lint: 2 errors", lines: ["one", "two"], fix: "", check: "", merge: "", item: "" } });
  assert.equal(list.hidden, false, "it closed by itself");
  assert.equal(list.children.length, 2);
  assert.ok(c.box.children[1].children[1].hidden, "Fix while it can't be fixed");
});
