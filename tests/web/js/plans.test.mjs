// The Plans page (commit 20a): the sheets, one plan's page, and that everything in them is text. Run by test_js.py.
import { test } from "node:test";
import assert from "node:assert/strict";

import { createDecisions } from "../../../src/daedalus/web/static/decisions.js";
import { createPlans, matching, settled } from "../../../src/daedalus/web/static/plans.js";
import { all, button, byClass, click, fakeDoc, find, seen } from "./fakedom.mjs";

const EVIL = '<img src=x onerror="alert(1)">';
const WORDS = { heading: "Plans", search: "Search plans", stands: "Where it stands", tasks: "Tasks", empty: "No plans yet.", none_found: "No plan matches that.", finished: "" };
const TALK = { want: "What do you want to build?", hint: "Say it here.", go: "Plan it", watch: "Watch on the graph", read: "Read the plan", how: "How they planned it" };
const card = (ref, more = {}) => ({ ref, title: `Plan ${ref}`, summary: "adds a thing", status: "ready", label: "Ready to add", tone: "good",
  now: "", groups: [{ name: "First", rows: [{ id: "t1", who: "Backend", what: "A way to add", state: "Done", tone: "good" }] }], finished: false, ...more });
const PAGE = { back: "All plans", stands: "Where it stands", tasks: "Tasks", waiting: "Waiting for you", decisions: "Decisions", no_decisions: "None.",
  answered: "Answered without you", saved: "Saved for Claude", notes: "Notes", files: "What changed", reads: "What Claude read", versions: "Versions",
  whole: "Read the whole plan", spec: "Read what it was asked for", no_tries: "No tries yet.", open_note: "Open the note", asked: "What it was given",
  log: "Read its log", diff: "Line by line", source: "The plan's raw text", output: "What the tests said" };
const ACTIONS = { drop: "Don't build this plan", reject: "Turn it down", why_not: "Why not?", run: "Run", resume: "Resume", stop: "Stop all", discard: "Discard this plan's work", working: "Working on it…" };
const PLAIN_WORDS = { brings: "What it installs for you", one_choice: "One choice for you", choices: "{n} choices for you", follows: "Your decisions it follows", leaves: "What it leaves alone", not: "Not part of this plan:",
  more: "More detail", start: "Approve and start", back: "Send it back to Claude", change: "Ask for changes", change_hint: "What should be different?", send: "Send to Claude",
  never_mind: "Never mind", pick: "Choose first: {left}", from: "Where this comes from", unseen: "Settled without asking", open: "Open it", suggested: "I'd pick this", get: "You get", give_up: "You give up", extra: "Extra work", choose: "Choose this" };
const plain = (more = {}) => ({ title: "X", one: "People can add numbers.", now: "", made: "", adds: "What it adds, and who does it", cost: "Up to $0.30", choices: [], follows: [], leaves: "", not: [],
  groups: [{ name: "First", rows: [{ id: "t1", who: "Backend", what: "A way to add", state: "", tone: "" }] },
    { name: "Last", rows: [{ id: "t2", who: "Tests", what: "Checks for it", state: "", tone: "" }] }], ...more });
const choice = (more = {}) => ({ question: "How is it saved?", picked: 0, others: "", none: "",
  options: [{ n: 1, name: "Two stops", good: "It's short", but: "No time", extra: "None", back: false, why: "You chose it before", ref: "[[stops]]", basis: "" },
    { n: 2, name: "With the time", good: "It's exact", but: "It gets old", extra: "Big. The plan goes back to Claude first", back: true, why: "", ref: "", basis: "" }], ...more });
const detail = (more = {}) => ({ plain: plain(), plain_words: PLAIN_WORDS, ref: "x-v1", title: "X", summary: "adds x", label: "In progress", tone: "good", why: "", words: PAGE, newer: null, spec: "[[spec]]",
  stands: { text: "1 of 2 done", note: "The orchestrator wrote this", stale: false }, decisions: [], without_you: [], saved: [], notes: [], files: [], files_note: "Nothing yet",
  reads: { none: "", parts: [{ heading: "It was given 1 file:", lines: ["a.py: why"] }], missing: "Say so in Ask for changes." }, versions: [],
  problem: "", output: "", source: "", actions: { words: ACTIONS, note: "" },
  tasks: [{ id: "t1", title: "t1: Add x", state: "Done", tone: "good", facts: "Backend", note: "", plan: ["Add x"],
    tries: [{ n: 1, text: "Try 1, done: added x", guards: [{ mark: "✓", held: true, text: "The check passed.", detail: "" }], window: { agent: "backend", part: "r:t1:1", text: "See it" } }] }], ...more });

async function page(answers) {
  const doc = fakeDoc(), box = doc.createElement("main"), went = [], opened = [], did = [];
  const plans = createPlans({ doc, box, later: (fn) => fn(), act: (name, args) => did.push([name, args]), stop: () => did.push(["stop"]), go: (p) => went.push(p), openNote: (r) => opened.push(["note", r]), openPlan: (r) => opened.push(["plan", r]),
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
  return { plans, box, went, opened, did, refs: () => all(box, (e) => e.className === "doc").map((e) => e.href.split("/").pop()) };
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
  const answers = { "/api/plan_cards": { cards: [card("a"), card("b")], words: WORDS, talk_words: TALK } };
  const w = await page(answers);
  await w.plans.show({ view: "plans" });
  const grid = byClass(w.box, "docs");
  grid.listeners.pointerenter();
  answers["/api/plan_cards"] = { cards: [card("c"), card("b"), card("a", { label: "Merged", finished: true })], words: { ...WORDS, finished: "Finished (1)" }, talk_words: TALK };
  await w.plans.refresh();
  assert.deepEqual(w.refs(), ["a", "b"], "a card jumped while he was pointing at it");
  assert.match(seen(grid), /Merged/);
  grid.listeners.pointerleave();
  assert.deepEqual(w.refs(), ["c", "b", "a"]);
  assert.ok(!seen(w.box).includes("Plan a"), "a finished plan is under Finished, closed");
});

test("with no plans it says how to get one", async () => {
  const w = await page({ "/api/plan_cards": { cards: [], words: WORDS, talk_words: TALK } });
  await w.plans.show({ view: "plans" });
  assert.match(seen(w.box), /No plans yet\./);
});

test("everything from a plan is text: markup stays characters", async () => { // break 5, and 23d's break 8; fakedom throws on any HTML
  const rows = [{ id: "t1", who: EVIL, what: EVIL, state: EVIL, tone: "" }];
  const w = await page({ "/api/plan_cards": { cards: [card("a", { title: EVIL, summary: EVIL, now: EVIL, groups: [{ name: "First", rows }] })], words: WORDS, talk_words: TALK },
    "/api/plan_page": detail({ plain: plain({ title: EVIL, one: EVIL, now: EVIL, made: EVIL, cost: EVIL, leaves: EVIL, not: [EVIL], groups: [{ name: EVIL, rows }], follows: [{ text: EVIL, ref: "" }],
        choices: [choice({ question: EVIL, others: EVIL, none: EVIL, options: [{ n: 1, name: EVIL, good: EVIL, but: EVIL, extra: EVIL, why: EVIL, ref: "", basis: EVIL }] })] }), actions: { words: ACTIONS, note: "", approve: { id: "p1" } },
      stands: { text: EVIL, note: "", stale: false }, decisions: [{ text: EVIL, ref: null }],
      saved: [{ question: EVIL, answer: EVIL }], files: [{ path: "a.py", text: "a.py: 1 added" }] }),
    "/api/plan_file": { lines: [{ kind: "add", text: `+${EVIL}` }], cut: "" } });
  await w.plans.show({ view: "plans" });
  assert.equal(seen(w.box).split(EVIL).length - 1, 7, "markup in a plan isn't shown as its characters"); // the title twice
  await w.plans.show({ view: "plan", ref: "x-v1" });
  assert.equal(seen(w.box).split(EVIL).length - 1, 21, "a plain field isn't shown as its characters");
  byClass(w.box, "more").open = true;
  const file = byClass(w.box, "file");
  file.open = true;
  file.listeners.toggle();
  await new Promise((r) => { setTimeout(r); });
  assert.ok(seen(w.box).includes(`+${EVIL}`));
  assert.equal(all(w.box, (e) => ["img", "script"].includes(e.tag)).length, 0);
});

test("a plan's page says what it adds first, and the rest is one press away", async () => {
  const w = await page({ "/api/plan_page": detail({ plain: plain({ follows: [{ text: "Errors go to the reader", ref: "[[errors]]" }], leaves: "Saving stays as it is.", not: ["Taking away"], brings: [{ text: "A tool for testing the page", name: "vitest" }] }) }) });
  await w.plans.show({ view: "plan", ref: "x-v1" });
  assert.equal(seen(w.box), "All plans|In progress|X|People can add numbers.|What it adds, and who does it|First|Backend|A way to add|Last|Tests|Checks for it|Waiting for you|Nothing.|"
    + "What it installs for you|A tool for testing the page|Your decisions it follows|Errors go to the reader |Open it|What it leaves alone|Saving stays as it is.|Not part of this plan:|Taking away|More detail");
  const more = byClass(w.box, "more");
  more.open = true;
  await w.plans.refresh();
  assert.ok(byClass(w.box, "more").open, "an update closed what he was reading");
  assert.match(seen(more), /Where it stands\|1 of 2 done/);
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
  answers["/api/plan_page"] = detail({ label: "Something went wrong", tone: "warn" });
  await w.plans.refresh();
  assert.equal(byClass(w.box, "task"), task, "the task he was reading was built again");
  assert.match(seen(w.box), /Something went wrong/);
  answers["/api/plan_page"] = new Error("There's no plan called x-v1 in this project.");
  await w.plans.refresh();
  assert.match(seen(w.box), /no plan called x-v1/);
  answers["/api/plan_page"] = detail();
  await w.plans.refresh();
  assert.ok(find(w.box, (e) => e.tag === "h1" && e.textContent === "X"), "and it comes back");
});

const LIVE = { live: true, actions: true };
async function planPage(actions, said = {}) {
  const answers = { "/api/plan_page": detail({ plain: plain(said), actions: { words: ACTIONS, note: "", ...actions } }) };
  const w = await page(answers);
  await w.plans.show({ view: "plan", ref: "x-v1" });
  w.plans.setEnabled(LIVE);
  return { ...w, answers, text: (hint) => find(w.box, (e) => e.tag === "input" && e.attrs["aria-label"] === hint) };
}

test("Approve and start sends what he picked, and one that changes the tasks says it goes back to Claude instead", async () => { // 23d's break 6
  const w = await planPage({ approve: { id: "p1" }, change: { plan: "x-v1" } }, { choices: [choice()] });
  const radio = (n) => all(w.box, (e) => e.type === "radio")[n];
  assert.match(seen(w.box), /One choice for you\|How is it saved\?\|I'd pick this\|Two stops\|You chose it before\|Open it\|You get\|It's short\|You give up\|No time\|Extra work\|None/);
  assert.equal(all(w.box, (e) => e.type === "radio" && e.checked).length, 0, "it was chosen for him");
  const before = radio(1);
  click(button(w.box, "Approve and start"), false);
  assert.deepEqual(w.did, [], "a click he didn't make counted");
  radio(1).listeners.change();
  assert.equal(radio(1), before, "the choice he's on was built again, and the keyboard lost its place");
  assert.equal(button(w.box, "Approve and start"), undefined, "it says it starts, and it won't");
  click(button(w.box, "Send it back to Claude"));
  assert.deepEqual(w.did, [["approve", { plan: "p1", picks: [2] }]]);
  assert.match(seen(w.box), /Working on it…/);
  assert.ok(w.plans.done("approve", false, "The spec has moved."));
  assert.match(seen(w.box), /The spec has moved\./);
  radio(0).listeners.change();
  click(button(w.box, "Approve and start"));
  click(button(w.box, "Approve and start"));
  assert.deepEqual(w.did.slice(1), [["approve", { plan: "p1", picks: [1] }]], "it asked the server twice");
});

test("★ nothing is picked for him, whatever anyone would pick, and Approve says what's missing until he has chosen all of it", async () => { // 26c's break 3
  const other = choice({ question: "Whose $& is it?" });
  const w = await planPage({ approve: { id: "p1" } }, { choices: [choice({ picked: 1 }), other] });
  assert.equal(button(w.box, "Approve and start").disabled, true, "Approve works before he has chosen");
  assert.match(seen(w.box), /Choose first: How is it saved\? Whose \$& is it\?/);
  assert.equal(all(w.box, (e) => e.type === "radio" && e.checked).length, 0);
  all(w.box, (e) => e.type === "radio")[0].listeners.change();
  assert.equal(button(w.box, "Approve and start").disabled, true, "one of two was enough");
  assert.match(seen(w.box), /Choose first: Whose \$& is it\?/);
  click(button(w.box, "Approve and start"));
  assert.deepEqual(w.did, []);
  all(w.box, (e) => e.type === "radio")[2].listeners.change();
  click(button(w.box, "Approve and start"));
  assert.deepEqual(w.did, [["approve", { plan: "p1", picks: [1, 1] }]]);
});

test("★ where each line comes from, and what he didn't ask for in one closed line at the end", async () => { // 26c
  const from = [{ text: "People can answer a question", lines: [{ name: "Your idea", quote: `one question ${EVIL}`, ref: "", gone: "" }, { name: "One of your decisions", quote: "by the multiple", ref: "[[scoring]]", gone: "Gone." }], none: "" },
    { text: "A share button", lines: [], none: "Nothing says where this comes from." }];
  const w = await page({ "/api/plan_page": detail({ plain: plain({ from, unseen: ["One file for each kind of question"], ideas: { title: "2 ideas you didn't ask for", lines: ["A dark look", EVIL] } }) }) });
  await w.plans.show({ view: "plan", ref: "x-v1" });
  assert.ok(!seen(w.box).includes("Where this comes from") && !seen(w.box).includes("A dark look"), "it isn't closed");
  assert.ok(seen(w.box).endsWith("2 ideas you didn't ask for"), "they aren't last");
  const more = byClass(w.box, "more");
  more.open = true;
  const said = seen(more);
  assert.ok(said.includes("Where this comes from|People can answer a question|Your idea: |one question"), said);
  assert.ok(said.includes("by the multiple") && said.includes("Gone.") && said.includes("A share button|Nothing says where this comes from.") && said.includes("Settled without asking|One file for each kind of question"), said);
  click(button(more, "Open it"));
  assert.deepEqual(w.opened, [["note", "[[scoring]]"]]);
  const ideas = all(w.box, (e) => e.tag === "details" && e.className.includes("part")).at(-1);
  ideas.open = true;
  ideas.listeners.toggle();
  assert.ok(seen(ideas).includes(`A dark look|${EVIL}`));
});

test("asking for changes sends his words, and turning a plan down needs his reason", async () => {
  const w = await planPage({ approve: { id: "p1" }, drop: { id: "p1" }, change: { plan: "x-v1" } });
  click(button(w.box, "Ask for changes"));
  const f = w.text("What should be different?");
  assert.equal(f.doc.activeElement, f);
  assert.equal(button(w.box, "Send to Claude").disabled, true);
  f.value = " fewer parts ";
  f.listeners.input();
  await w.plans.refresh();
  assert.equal(w.text("What should be different?"), f, "what he was typing was cleared");
  click(button(w.box, "Send to Claude"));
  assert.deepEqual(w.did.pop(), ["change", { plan: "x-v1", text: " fewer parts " }], "★ his words go as he wrote them");
  w.plans.done("change", true, "It goes back to Claude.");
  assert.ok(button(w.box, "Ask for changes") && seen(w.box).includes("It goes back to Claude."));
  const drop = byClass(w.box, "drop").children[0];
  drop.open = true;
  drop.listeners.toggle();
  const no = button(w.box, "Turn it down");
  assert.equal(no.disabled, true);
  w.text("Why not?").value = " too big ";
  w.text("Why not?").listeners.input();
  click(no);
  assert.deepEqual(w.did.pop(), ["reject", { plan: "p1", reason: "too big" }]);
});

test("what they couldn't settle is at the top as text, his words are kept line for line, and he can stop or go on with a request", async () => {
  const w = await planPage({ planning: [{ label: "Try again", name: "planning_again", args: { id: "p1" } }, { label: "Don't plan it", name: "planning_drop", args: { id: "p1" } }] }, {});
  w.answers["/api/plan_page"] = detail({ ...w.answers["/api/plan_page"], unsettled: { heading: "What isn't settled", who: "They couldn't settle this.", lines: [EVIL] },
    asked_for: { heading: "What you asked for", words: [`Save a trip,\n  twice ${EVIL}`] }, by: "Claude wrote it." });
  await w.plans.refresh();
  const said = seen(w.box);
  assert.ok(said.indexOf(EVIL) > 0 && said.indexOf("What isn't settled") < said.indexOf("What it adds, and who does it"), "it isn't at the top");
  assert.equal(find(w.box, (e) => e.className === "code his").textContent, `Save a trip,\n  twice ${EVIL}`);
  click(button(w.box, "Try again"));
  assert.deepEqual(w.did.pop(), ["planning_again", { id: "p1" }]);
});

test("discarding work that isn't in main waits for the plan's name, and what he typed survives a change", async () => {
  const w = await planPage({ discard: { plan: "x-v1", type: "x-v1", note: "This throws away 2 commits." } });
  const fold = byClass(w.box, "discard");
  fold.open = true;
  fold.listeners.toggle();
  const b = button(w.box, "Discard this plan's work");
  assert.equal(b.disabled, true, "Discard works before the name is typed");
  w.text("x-v1").value = "x-v";
  w.text("x-v1").listeners.input();
  assert.equal(b.disabled, true);
  w.answers["/api/plan_page"] = detail({ actions: { words: ACTIONS, note: "", discard: { plan: "x-v1", type: "x-v1", note: "This throws away 3 commits." } } });
  await w.plans.refresh();
  assert.equal(w.text("x-v1").value, "x-v", "what he was typing was cleared");
  w.text("x-v1").value = "x-v1";
  w.text("x-v1").listeners.input();
  click(button(w.box, "Discard this plan's work"));
  assert.deepEqual(w.did, [["discard", { plan: "x-v1", typed: "x-v1" }]]);
});

test("a tab without the session can press nothing, Stop works while something runs, and a blocked Run says why", async () => {
  const w = await planPage({ merge: { slug: "plan-x-v1", label: "Merge x", note: "main has changed." }, run: { name: "run", label: "Run", args: { plan: "x-v1" }, blocked: "Another plan is running.", note: "" }, stop: true });
  assert.equal(button(w.box, "Run").disabled, true);
  assert.match(seen(w.box), /Another plan is running\./);
  w.plans.setEnabled({ live: true, actions: false });
  assert.deepEqual([button(w.box, "Merge x").disabled, button(w.box, "Stop all").disabled], [true, false]);
  click(button(w.box, "Stop all"));
  assert.deepEqual(w.did, [["stop"]]);
  w.plans.setEnabled({ live: false, actions: false });
  assert.ok(all(w.box, (e) => ["Merge x", "Run", "Stop all"].includes(e._text) && !e.disabled).length === 0);
});
