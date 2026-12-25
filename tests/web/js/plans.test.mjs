// The Plans page (commit 20a): the sheets, one plan's page, and that everything in them is text. Run by test_js.py.
import { test } from "node:test";
import assert from "node:assert/strict";

import { createDecisions } from "../../../src/daedalus/web/static/decisions.js";
import { createPlans, matching, settled } from "../../../src/daedalus/web/static/plans.js";
import { all, button, byClass, click, fakeDoc, find, seen } from "./fakedom.mjs";

const EVIL = '<img src=x onerror="alert(1)">';
const WORDS = { heading: "Plans", search: "Search plans", stands: "Where it stands", tasks: "Tasks", empty: "No plans yet.", none_found: "No plan matches that.", finished: "" };
const card = (ref, more = {}) => ({ ref, title: `Plan ${ref}`, summary: "adds a thing", status: "ready", label: "Ready to merge", tone: "good",
  why: "", stands: "1 of 1 task done.", stands_note: "", tasks: ["Add it: Done"], finished: false, ...more });
const PAGE = { back: "All plans", stands: "Where it stands", tasks: "Tasks", waiting: "Waiting for you", decisions: "Decisions", no_decisions: "None.",
  answered: "Answered without you", saved: "Saved for Claude", notes: "Notes", files: "What changed", reads: "What Claude read", versions: "Versions",
  whole: "Read the whole plan", spec: "Read what it was asked for", no_tries: "No tries yet.", open_note: "Open the note", asked: "What it was given" };
const detail = (more = {}) => ({ ref: "x-v1", title: "X", summary: "adds x", label: "In progress", tone: "good", why: "", words: PAGE, newer: null, spec: "[[spec]]",
  stands: { text: "1 of 2 done", note: "The orchestrator wrote this", stale: false }, decisions: [], without_you: [], saved: [], notes: [], files: [], files_note: "Nothing yet",
  reads: { heading: "Claude read 1 file", refused: [], outside: [], inside_text: "", inside: [] }, versions: [],
  tasks: [{ id: "t1", title: "t1: Add x", state: "Done", tone: "good", facts: "Backend", note: "", plan: ["Add x"],
    tries: [{ n: 1, text: "Try 1, done: added x", guards: [{ mark: "✓", held: true, text: "The check passed.", detail: "" }], window: { agent: "backend", part: "r:t1:1", text: "See it" } }] }], ...more });

async function page(answers) {
  const doc = fakeDoc(), box = doc.createElement("main"), went = [], opened = [];
  const plans = createPlans({ doc, box, go: (p) => went.push(p), openNote: (r) => opened.push(["note", r]), openPlan: (r) => opened.push(["plan", r]),
    openWindow: (a, p) => opened.push(["window", a, p]),
    api: async (path) => {
      const got = answers[path.split("?")[0]];
      if (got instanceof Error) throw got;
      return got;
    },
    waiting() {
      const b = doc.createElement("div");
      const d = createDecisions({ doc, box: b, empty: "Nothing.", scroller: null, act() {}, openNote() {} });
      return { box: b, answered: d.answered, setAnswered: d.setAnswered, openFirst: d.openFirst, set: () => d.set({ items: [] }) };
    } });
  return { plans, box, went, opened, refs: () => all(box, (e) => e.className === "doc").map((e) => e.href.split("/").pop()) };
}

test("search looks at titles and summaries, every word of it", () => {
  const cards = [card("a", { title: "Add power", summary: "for numbers" }), card("b", { title: "Fix errors", summary: "power fails cleanly" })];
  assert.deepEqual(matching(cards, " POWER ").map((c) => c.ref), ["a", "b"]);
  assert.deepEqual(matching(cards, "power numbers").map((c) => c.ref), ["a"]);
  assert.equal(matching(cards, "").length, 2);
});

test("no card moves, comes or goes while the pointer is over the grid, and its words still change", async () => {
  assert.deepEqual(settled(["a", "b"], ["b", "c", "a"], true), ["a", "b"]);
  assert.deepEqual(settled(["a", "b"], ["b", "c", "a"], false), ["b", "c", "a"]);
  const answers = { "/api/plan_cards": { cards: [card("a"), card("b")], words: WORDS } };
  const w = await page(answers);
  await w.plans.show({ view: "plans" });
  const grid = byClass(w.box, "docs");
  grid.listeners.pointerenter();
  answers["/api/plan_cards"] = { cards: [card("c"), card("b"), card("a", { label: "Merged", finished: true })], words: { ...WORDS, finished: "Finished (1)" } };
  await w.plans.refresh();
  assert.deepEqual(w.refs(), ["a", "b"], "a card jumped while he was pointing at it");
  assert.match(seen(grid), /Merged/);
  grid.listeners.pointerleave();
  assert.deepEqual(w.refs(), ["c", "b", "a"]);
  assert.ok(!seen(w.box).includes("Plan a"), "a finished plan is under Finished, closed");
});

test("with no plans it says how to get one", async () => {
  const w = await page({ "/api/plan_cards": { cards: [], words: WORDS } });
  await w.plans.show({ view: "plans" });
  assert.match(seen(w.box), /No plans yet\./);
});

test("everything from a plan is text: markup stays characters", async () => { // break 5; fakedom throws on any HTML
  const w = await page({ "/api/plan_cards": { cards: [card("a", { title: EVIL, summary: EVIL, stands: EVIL, tasks: [EVIL] })], words: WORDS },
    "/api/plan_page": detail({ title: EVIL, summary: EVIL, stands: { text: EVIL, note: "", stale: false }, decisions: [{ text: EVIL, ref: null }],
      saved: [{ question: EVIL, answer: EVIL }], files: [{ path: "a.py", text: "a.py: 1 added" }] }),
    "/api/plan_file": { lines: [{ kind: "add", text: `+${EVIL}` }], cut: "" } });
  await w.plans.show({ view: "plans" });
  assert.equal(seen(w.box).split(EVIL).length, 6, "markup in a plan isn't shown as its characters");
  await w.plans.show({ view: "plan", ref: "x-v1" });
  const file = byClass(w.box, "file");
  file.open = true;
  file.listeners.toggle();
  await new Promise((r) => { setTimeout(r); });
  assert.ok(seen(w.box).includes(`+${EVIL}`));
  assert.equal(all(w.box, (e) => e.tag === "img").length, 0);
});

test("a plan's page keeps what he opened when something else changes, and its links only open views", async () => {
  const answers = { "/api/plan_page": detail() };
  const w = await page(answers);
  await w.plans.show({ view: "plan", ref: "x-v1" });
  const task = byClass(w.box, "task");
  assert.ok(!seen(task).includes("Try 1"));
  task.open = true;
  task.listeners.toggle();
  assert.match(seen(task), /Try 1, done: added x\|✓ The check passed\./);
  click(button(task, "See it"));
  click(button(w.box, "Read the whole plan"));
  click(button(w.box, "All plans"));
  assert.deepEqual([w.opened, w.went], [[["window", "backend", "r:t1:1"], ["plan", "x-v1"]], ["/plans"]]);
  answers["/api/plan_page"] = detail({ label: "Needs revision", tone: "warn" });
  await w.plans.refresh();
  assert.equal(byClass(w.box, "task"), task, "the task he was reading was built again");
  assert.match(seen(w.box), /Needs revision/);
  answers["/api/plan_page"] = new Error("There's no plan called x-v1 in this project.");
  await w.plans.refresh();
  assert.match(seen(w.box), /no plan called x-v1/);
  answers["/api/plan_page"] = detail();
  await w.plans.refresh();
  assert.ok(find(w.box, (e) => e.tag === "h1" && e.textContent === "X"), "and it comes back");
});
