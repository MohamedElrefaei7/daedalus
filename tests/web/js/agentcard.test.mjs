// An agent's card and its dot, and its errors with Fix, which only a real click presses. Run by test_js.py.
import { test } from "node:test";
import assert from "node:assert/strict";

import { createAgentCard, createCards, createLint } from "../../../src/daedalus/web/static/agentcard.js";
import { button, byClass, click, fakeDoc, seen } from "./fakedom.mjs";

const LINT = { text: "1 small problem", lines: ["src/a.py, line 1: F401 <b>x</b>"], fix: "Fix", check: "", merge: "", item: "" };
const AGENT = { slug: "backend", name: "Backend", doing: "Nothing to do right now", state: "", tone: "dim", working: false, dot: "Idle" };

function errors(lint = LINT) {
  const pressed = [];
  const c = createLint(fakeDoc(), { fix: (who) => pressed.push(`fix ${who}`), check: (who) => pressed.push(`check ${who}`), openItem: (id) => pressed.push(`item ${id}`) });
  c.update("backend", lint);
  return { c, pressed };
}

function card(a = AGENT) {
  const doc = fakeDoc();
  const did = [];
  const c = createAgentCard(doc, { open: () => did.push("open"), point: (on) => did.push(on) });
  c.setKnown(true);
  c.update(a);
  return { doc, c, did, dot: byClass(c.box, "dot") };
}

test("★ the dot is green only while something runs for it, and there's none without a connection", () => {
  const { c, dot } = card();
  const says = () => [dot.hidden, dot.classList.contains("on"), dot.getAttribute("aria-label"), dot.getAttribute("data-say")];
  assert.deepEqual(says(), [false, false, "Idle", "Idle"]);
  c.update({ ...AGENT, working: true, dot: "Working", doing: "Editing src/a.py" });
  assert.deepEqual(says(), [false, true, "Working", "Working"]);
  c.update(AGENT);
  assert.deepEqual(says(), [false, false, "Idle", "Idle"], "it stays green after the last call");
  c.setKnown(false);
  c.update({ ...AGENT, working: true, dot: "Working" });
  assert.equal(dot.hidden, true, "it says what it can't know");
  c.setKnown(true);
  assert.equal(dot.hidden, false);
});

test("★ an update changes the card where it is, so the keyboard and the pointer stay on it", () => {
  const { doc, c, did } = card();
  const before = [...c.box.children];
  c.box.focus();
  c.update({ ...AGENT, name: "API", state: "t1, try 2 of 4", tone: "good", working: true, dot: "Working" });
  assert.equal(doc.activeElement, c.box);
  assert.ok(before.every((e, i) => e === c.box.children[i]) && before.length === c.box.children.length, "it was drawn again");
  assert.equal(seen(c.box), "API|Nothing to do right now|t1, try 2 of 4");
  click(c.box);
  assert.deepEqual(did, ["open"]);
});

test("★ pointing at a card, or focusing it, calls its agent on the graph", () => {
  const { c, did } = card();
  for (const e of ["pointerenter", "pointerleave", "focus", "blur"]) c.box.listeners[e]();
  assert.deepEqual(did, [true, false, true, false]);
});

test("★ an agent that joins or leaves doesn't touch the other cards", () => {
  const doc = fakeDoc();
  const box = doc.createElement("div");
  const did = [];
  const cards = createCards(doc, box, { open: (s) => did.push(s), point() {} });
  const team = (...slugs) => slugs.map((slug) => ({ ...AGENT, slug, name: slug }));
  cards.set(team("orchestrator", "backend", "tests"));
  const [first, backend, tests] = box.children;
  backend.focus();
  cards.set(team("orchestrator", "accessibility", "backend", "tests", "claude"));
  assert.deepEqual(box.children.map((c) => c.children[0].textContent), ["orchestrator", "accessibility", "backend", "tests", "claude"]);
  cards.set(team("orchestrator", "backend", "tests"));
  assert.deepEqual([box.children[0] === first, box.children[1] === backend, box.children[2] === tests], [true, true, true]);
  assert.deepEqual([doc.activeElement === backend, first.moves + backend.moves + tests.moves], [true, 0], "a card was moved, which drops its focus");
  click(box.children[1]);
  assert.deepEqual(did, ["backend"]);
});

test("Fix is his click, and never a script's or a tab's without the session", () => {
  const { c, pressed } = errors();
  const b = button(c.box, "Fix");
  click(b, false);
  assert.deepEqual(pressed, [], "a script pressed it");
  c.setEnabled(false);
  click(b);
  assert.deepEqual(pressed, [], "a tab without the session pressed it");
  c.setEnabled(true);
  click(b);
  assert.deepEqual(pressed, ["fix backend"]);
});

test("Check now is his click too, and one press is enough until the look is over", () => {
  const { c, pressed } = errors({ text: "Not checked for small problems", lines: ["Its environment isn't built."], fix: "", check: "Check now", merge: "", item: "" });
  const b = button(c.box, "Check now");
  click(b, false);
  assert.deepEqual(pressed, [], "a script pressed it");
  click(b);
  click(b);
  assert.deepEqual(pressed, ["check backend"], "it was asked for twice");
  c.free();
  click(b);
  assert.deepEqual(pressed, ["check backend", "check backend"]);
});

test("a fix that waits to be merged is a link to its item, never a merge", () => {
  const { c, pressed } = errors({ ...LINT, fix: "", merge: "Its last fix waits for you to merge it", item: "i7" });
  assert.ok(c.box.children[0].children[1].hidden, "Fix is offered while its last one waits");
  click(button(c.box, "Its last fix waits for you to merge it"));
  assert.deepEqual(pressed, ["item i7"]);
});

test("its errors open behind the count, as text, and a new look leaves them as he had them", () => {
  const { c } = errors();
  const list = c.box.children[2], count = button(c.box, "1 small problem");
  assert.equal(list.hidden, true);
  click(count);
  assert.equal(list.hidden, false);
  assert.equal(list.children[0].textContent, LINT.lines[0]);
  c.update("backend", { text: "Lint: 2 errors", lines: ["one", "two"], fix: "", check: "", merge: "", item: "" });
  assert.equal(list.hidden, false, "it closed by itself");
  assert.equal(list.children.length, 2);
  assert.ok(c.box.children[0].children[1].hidden, "Fix while it can't be fixed");
  c.update("tests", { text: "", lines: [], fix: "", check: "", merge: "", item: "" });
  assert.ok(c.box.hidden, "there's nothing to say");
  c.say("backend", "It can't be fixed now");
  assert.ok(!seen(c.box).includes("can't"), "said in another agent's window");
  c.update("backend", LINT);
  assert.ok(!list.hidden && seen(c.box).includes("It can't be fixed now"));
});
