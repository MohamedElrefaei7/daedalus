// Asking for a plan, and the conversation it's planned in (commit 23f). Run by test_js.py.
import { test } from "node:test";
import assert from "node:assert/strict";

import { createTalk } from "../../../src/daedalus/web/static/talk.js";
import { all, button, byClass, click, fakeDoc, find, seen } from "./fakedom.mjs";

const EVIL = '<img src=x onerror="alert(1)">';
const WORDS = { want: "What do you want to build?", hint: "Say it here.", go: "Plan it", watch: "Watch on the graph", read: "Read the plan", how: "How they planned it" };
const STOP = { name: "planning_stop", args: { id: "p1" }, label: "Stop planning" };
const step = (line, more = {}) => ({ who: "Claude", line, full: "", ...more });
const talking = (more = {}) => ({ id: "p1", state: "planning", title: "Planning", words: "Save  trips.", why: "", now: "Claude is working on the plan.", plan: "", steps: [step("Started")], buttons: [STOP], ...more });

function panel() {
  const doc = fakeDoc(), did = [], went = [];
  const t = createTalk({ doc, act: (name, args) => did.push([name, args]), go: (p) => went.push(p) });
  t.setEnabled({ live: true });
  t.set(null, WORDS);
  const input = find(t.box, (e) => e.tag === "textarea"), send = find(t.box, (e) => e.className === "btn go");
  return { t, did, went, input, send,
    type(text) { input.value = text; input.listeners.input(); },
    submit(trusted = true) { byClass(t.box, "want").listeners.submit({ isTrusted: trusted, preventDefault() {} }); } };
}

test("his words go out exactly, once, and stay in the field until they were taken", () => {
  const w = panel();
  assert.ok(w.send.disabled, "there's nothing to plan yet");
  assert.ok(byClass(w.t.box, "talk").hidden);
  w.type("  Save  trips,\nfor riders ");
  w.submit(false);
  assert.deepEqual(w.did, [], "only he can send it");
  w.submit();
  w.submit();
  assert.deepEqual(w.did, [["plan", { text: "  Save  trips,\nfor riders " }]], "the second press sent it again");
  assert.ok(w.t.done("plan", false, "One at a time."));
  assert.equal(w.input.value, "  Save  trips,\nfor riders ", "a refusal lost what he wrote");
  assert.match(seen(w.t.box), /One at a time\./);
  w.submit();
  assert.ok(w.t.done("plan", true, "Planning has started."));
  assert.equal(w.input.value, "");
  assert.ok(!w.t.done("plan", true, ""), "an answer to nobody here");
});

test("while they plan nothing else can be sent, and he can stop it at once", () => {
  const w = panel();
  w.t.set(talking(), WORDS);
  w.type("Another thing");
  assert.ok(w.send.disabled);
  assert.ok(!byClass(w.t.box, "talk").hidden);
  click(button(w.t.box, "Watch on the graph"));
  assert.deepEqual(w.went, ["/"]);
  click(button(w.t.box, "Stop planning"));
  assert.deepEqual(w.did, [["planning_stop", {}]]);
});

test("a new step is added under the others, and what he opened stays open", () => {
  const w = panel();
  w.t.set(talking({ steps: [step("Asked: whose is a trip?", { full: "Whose is a trip, exactly?" })] }), WORDS);
  const first = find(w.t.box, (e) => e.className === "what" && e.tag === "details"), stop = button(w.t.box, "Stop planning");
  first.open = true;
  w.t.set(talking({ steps: [step("Asked: whose is a trip?", { full: "Whose is a trip, exactly?" }), step("Answered: the rider's", { who: "Orchestrator" })], now: "Next." }), WORDS);
  const now = find(w.t.box, (e) => e.className === "what" && e.tag === "details");
  assert.ok(now === first && now.open && button(w.t.box, "Stop planning") === stop, "it was built again");
  assert.equal(all(w.t.box, (e) => e.tag === "li").length, 2);
  w.t.set(talking({ id: "p2", steps: [step("Started")] }), WORDS);
  assert.equal(all(w.t.box, (e) => e.tag === "li").length, 1, "another conversation starts afresh");
});

test("a paused one can go on, and a finished one leads to its plan", () => {
  const w = panel();
  const again = { name: "planning_again", args: { id: "p1" }, label: "Try again" };
  w.t.set(talking({ state: "paused", title: "You stopped it", why: "Go on when you like.", now: "", buttons: [again] }), WORDS);
  assert.ok(!button(w.t.box, "Watch on the graph") && byClass(w.t.box, "now")?.hidden !== false);
  click(button(w.t.box, "Try again"));
  assert.deepEqual(w.did, [["planning_again", { id: "p1" }]]);
  w.t.done("planning_again", true, "");
  w.t.set(talking({ state: "done", title: "Ready for you: Saved trips", now: "", plan: "saved-trips-v1", buttons: [] }), WORDS);
  assert.ok(!byClass(w.t.box, "how").open && seen(w.t.box).includes("How they planned it"), "the plan comes before how it was made");
  click(button(w.t.box, "Read the plan"));
  assert.deepEqual(w.went, ["/plans/saved-trips-v1"]);
  w.type("More");
  assert.ok(!w.send.disabled, "he can ask for the next one");
});

test("everything in it is text", () => { // fakedom throws on any HTML
  const w = panel();
  w.t.set(talking({ title: EVIL, words: EVIL, why: EVIL, now: EVIL, steps: [{ who: EVIL, line: EVIL, full: EVIL }] }), WORDS);
  assert.equal(all(w.t.box, (e) => ["img", "script"].includes(e.tag)).length, 0);
  assert.equal(seen(w.t.box).split(EVIL).length - 1, 6, "the seventh is one press away");
});
