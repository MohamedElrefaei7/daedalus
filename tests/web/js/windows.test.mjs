// An agent's window (commit 17b, laid out in 20.0). Breaks 1, 2 and 8's target. Run by tests/web/test_js.py.
import { test } from "node:test";
import assert from "node:assert/strict";

import { blocks, createGlance, createLog, stepNode } from "../../../src/daedalus/web/static/windows.js";
import { atBottom, stayAtEnd } from "../../../src/daedalus/web/static/dom.js";
import { all, byClass, click, fakeDoc, seen } from "./fakedom.mjs";

const EVIL = "<img src=x onerror=alert(1)>";
const WORDS = { one: "1 step: {doing}", many: "{n} steps: {doing}", bad_one: "1 step {how}: {doing}", bad_many: "{n} steps, {bad} {how}: {doing}",
  refused: "refused", failed: "failed", mixed: "failed or refused", output: "The run's own log, {n} lines", empty: "It hasn't done anything in this project yet." };
const step = (span, more = {}) => ({ span, id: 1, at: "2026-12-01T00:00:01Z", kind: "read", show: "step", turn: "", part: "", verb: "Read", rest: span,
  doing: `reading ${span}`, open: false, outcome: "ok", lines: [], ...more });
const say = (span, cls = "said", more = {}) => step(span, { kind: "say", show: "say", lines: [{ cls, text: `words of ${span}` }], ...more });

function log(pages, folded = () => true) {
  const doc = fakeDoc();
  const box = Object.assign(doc.createElement("div"), { scrollHeight: 1000, scrollTop: 0, clientHeight: 300 });
  const asked = [];
  const l = createLog({ doc, log: box, folded, fetchEntries: async (agent, at) => {
    asked.push({ agent, ...at });
    return { event: asked.length, row: 1, words: WORDS, entries: [], ...pages.shift() };
  } });
  const steps = () => all(box, (e) => e.className.split(" ").includes("st")).map((e) => e.children[1].textContent.trim());
  return { l, box, asked, steps };
}

test("every step is in the window, in order", async () => { // break 1
  const entries = [say("hi", "you"), step("a"), step("b", { kind: "write" }), step("quiet", { show: "none" }), step("c"), say("so"), step("d"),
    step("e", { turn: "T" }), step("mine", { part: "r:t1:1" }), step("T", { show: "line", turn: "T", lines: [{ cls: "said", text: "Tests asked something." }] }),
    step("f", { turn: "T" }), step("g")];
  const { l, steps, box } = log([{ entries }]);
  await l.open("orchestrator");
  assert.deepEqual(steps(), ["a", "b", "c", "d", "e", "f", "mine", "g"], "a step was dropped or moved");
  assert.deepEqual(box.children.map((n) => n.className), ["say", "steps", "say", "steps", "steps", "steps", "steps"]);
  assert.equal(seen(box), "words of hi|3 steps: reading c|words of so|1 step: reading d|Tests asked something.|1 step: reading mine|1 step: reading g");
  assert.deepEqual(blocks([step("x", { part: "1" }), step("y", { part: "2" })]).length, 2, "another try is another group");
});

test("a failed step is never folded away, and the closed line says so", async () => { // break 2
  const bad = step("b", { kind: "write", outcome: "refused", verb: "Wrote", lines: [{ cls: "result", text: "Refused by rule 6" }] });
  const { l, box } = log([{ entries: [step("a")] }, { entries: [bad] }, { entries: [step("c")] }, { entries: [{ ...bad, span: "d", outcome: "failed" }] }]);
  await l.open("orchestrator");
  const group = box.children[0];
  assert.ok(!group.open, "they start closed in the orchestrator's window");
  await l.refresh();
  assert.ok(seen(box).includes("Refused by rule 6"), "a failed step hides inside a closed group");
  assert.match(group.children[0].textContent, /^2 steps, 1 refused: /);
  click(group.children[0]); // he closes it himself
  await l.refresh();
  assert.ok(!group.open);
  await l.refresh();
  assert.ok(group.open, "another one failed");
  assert.match(group.children[0].textContent, /^4 steps, 2 failed or refused: /);
});

test("the other agents' groups start open, and what he opens or closes stays so", async () => {
  const { l, box } = log([{ entries: [step("a"), step("b")] }, { entries: [step("c")] }], () => false);
  await l.open("backend");
  const group = box.children[0];
  assert.ok(group.open);
  click(group.children[0]);
  await l.refresh();
  assert.ok(!group.open && box.children[0] === group);
});

test("every line is text: markup stays characters", () => { // break 8
  const n = stepNode(fakeDoc(), step("x", { kind: "run", verb: "Ran", rest: EVIL, lines: [{ cls: "result", text: `Exit 1 ${EVIL}` }, { cls: "code", text: EVIL }, { cls: "add", text: `+${EVIL}` }] }));
  assert.equal(n.textContent, `Ran| ${EVIL}|Exit 1 ${EVIL}|${EVIL}|+${EVIL}`);
  assert.equal(byClass(n, "code").children.length, 2, "a command's output and changed lines share one monospace box");
  assert.equal(stepNode(fakeDoc(), step("a", { outcome: "refused" })).className, "st act-read bad");
});

test("what a running plan prints is one closed line, whole behind it", async () => {
  const { l, box } = log([{ entries: [say("a")] }, { entries: [step("b")] }]);
  await l.open("orchestrator");
  l.output(`one ${EVIL}`);
  await l.refresh();
  l.output("two\nthree");
  assert.equal(seen(box), "words of a|The run's own log, 3 lines|1 step: reading b");
  assert.ok(box.children[1].textContent.includes(`one ${EVIL}|two\nthree`));
});

test("a step is updated in place, and only what's new is asked for", async () => {
  const { l, box, asked, steps } = log([{ event: 4, row: 2, entries: [step("a"), step("b", { open: true, outcome: "" })] }, { event: 6, row: 3, entries: [step("b"), step("c")] }]);
  await l.open("backend");
  const first = all(box, (e) => e.className === "st act-read")[0];
  await l.refresh();
  assert.deepEqual(steps(), ["a", "b", "c"]);
  assert.equal(all(box, (e) => e.className === "st act-read")[0], first);
  assert.deepEqual(asked, [{ agent: "backend", event: 0, row: 0 }, { agent: "backend", event: 4, row: 2 }]);
});

test("a message sits where it was sent, once, and its answer fills it in", async () => {
  const at = (n) => ({ at: `2026-12-01T00:00:0${n}Z` });
  const { l, steps } = log([{ entries: [step("a", at(1)), step("b", at(3))], messages: [step("msg", { ...at(2), open: true })] },
    { entries: [step("c", at(4))], messages: [step("msg", at(2))] }]);
  await l.open("backend");
  await l.refresh();
  assert.deepEqual(steps(), ["a", "msg", "b", "c"]);
});

test("the window scrolls itself only when it's already at the bottom, and the reply being written stays last", async () => {
  const { l, box } = log([{ entries: [say("a")] }, { entries: [say("b")] }, { entries: [say("c")] }, {}]);
  await l.open("backend");
  box.scrollTop = 100;
  await l.refresh();
  assert.equal(box.scrollTop, 100, "Mohamed was reading back");
  box.scrollTop = 660;
  assert.ok(atBottom(box));
  const tail = fakeDoc().createElement("div");
  l.setTail(tail);
  await l.refresh();
  assert.equal(box.scrollTop, 1000);
  assert.equal(box.children.at(-1), tail);
  l.setTail(null);
  await l.open("tests");
  assert.equal(seen(box), WORDS.empty);
});

test("★ a window starts with what it does now and what it did, and every step is closed below, all there", () => {
  const doc = fakeDoc(), make = (tag) => doc.createElement(tag);
  const [box, now, lately, every, steps, log_] = ["div", "p", "ul", "button", "div", "div"].map(make);
  const g = createGlance({ doc, box, now, lately, every, steps, log: Object.assign(log_, { scrollHeight: 900 }) });
  const got = { every: "Every step", nothing_yet: "Nothing yet", lately: ["Ran the checks. They passed", EVIL] };
  g.open(true);
  g.say("Changing the code, for “A list”.");
  g.set(got);
  assert.deepEqual([box.hidden, steps.hidden, every.textContent, every.getAttribute("aria-expanded")], [false, true, "Every step", "false"]);
  assert.deepEqual([now.textContent, lately.children.map((x) => x.textContent)], ["Changing the code, for “A list”.", got.lately]);
  const first = lately.children[0];
  g.set({ ...got });
  assert.equal(lately.children[0], first, "nothing changed, and it was made again");
  every.listeners.click({ isTrusted: true });
  assert.deepEqual([steps.hidden, every.getAttribute("aria-expanded"), log_.scrollTop], [false, "true", 900]);
  g.set({ ...got, lately: [] });
  assert.equal(steps.hidden, false, "what he opened was closed");
  assert.equal(seen(lately), "Nothing yet");
  g.open(true, true);
  assert.equal(steps.hidden, false, "he came for one of its steps");
  g.open(false);
  g.set(got);
  assert.deepEqual([box.hidden, steps.hidden, lately.children.length], [true, false, 0], "the orchestrator's window is its conversation");
});

test("a conversation at its end is at its end after a resize, and one he reads back in stays where it is (commit 26.0)", () => {
  const box = { scrollHeight: 1000, scrollTop: 700, clientHeight: 300, on: {}, addEventListener(n, fn) { this.on[n] = fn; } };
  let resized = null;
  stayAtEnd(box, class { constructor(fn) { resized = fn; } observe() {} });
  box.clientHeight = 100; // lower, and nobody scrolled
  resized();
  assert.equal(box.scrollTop, 1000, "it isn't at its end after the resize");
  box.scrollTop = 200;
  box.on.scroll();
  box.clientHeight = 300;
  resized();
  assert.equal(box.scrollTop, 200, "he was reading back, and it moved");
});
