// "Your idea" (commit 26c): his text to the letter, what he decided since beside its line, and what's open without asking him anything. Run by test_js.py.
import { test } from "node:test";
import assert from "node:assert/strict";

import { createIdea, pieces } from "../../../src/daedalus/web/static/idea.js";
import { all, button, byClass, click, fakeDoc, find, seen } from "./fakedom.mjs";

const WORDS = { title: "Your idea", none: "You haven't written it.", write: "Write it down", change: "Change it", save: "Save", cancel: "Never mind", whole: "Read all of it", less: "Show less", hint: "Your words.",
  earlier: "How it was before", again: "Try again", from: "From:", answer: "Answer it", answer_hint: "What you decide", settle: "Save as my decision", open: "Open it", working: "Saving…", quiet: "Nobody waits for these." };
const EVIL = '<img src=x onerror="alert(1)">';
const TEXT = `A dayly atlas.\r\n\r\nThe list is 20 trips,  allways. ${EVIL}\r\nIt's free.`;
const OPEN = [{ id: "p1", question: "How many days does a long trip add?", line: "It adds a few\ndays" }];
const data = (more = {}) => ({ words: WORDS, text: TEXT, sha: "a".repeat(64), wrong: "", beside: [], open: [], heading: "", state: "", again: false, earlier: [], most: 200000, ...more });

function page(d = data(), api = async () => ({ text: "before" })) {
  const doc = fakeDoc(), did = [], opened = [];
  const idea = createIdea({ doc, api, act: (name, args) => did.push([name, args]), openNote: (r) => opened.push(r), later: (fn) => fn() });
  idea.setEnabled({ live: true });
  idea.set(d);
  const box = () => find(idea.box, (e) => e.tag === "textarea");
  return { idea, did, opened, box, his: () => all(idea.box, (e) => e.className === "idea-his").map((e) => e.textContent).join("") };
}

test("★ his text is shown to the letter, and a decision that says otherwise stands beside its line", () => { // break 5
  const beside = [{ line: "the list is 20 trips, allways.", says: "You decided otherwise since: Thirty trips", ref: "[[list]]" }];
  const p = page(data({ beside }));
  assert.equal(p.his(), TEXT, "his words were changed on the way");
  const said = seen(p.idea.box);
  assert.ok(said.indexOf("allways") < said.indexOf("Thirty trips") && said.indexOf("Thirty trips") < said.indexOf("It's free."), said);
  click(button(p.idea.box, "Open it"));
  assert.deepEqual(p.opened, ["[[list]]"]);
  assert.equal(pieces("a b", [{ line: "not (there" }]).map((x) => x.text ?? "").join(""), "a b", "a line that's gone loses nothing");
});

test("★ what he saves goes as he wrote it, from the text he was shown, and only by his own press", () => {
  const p = page();
  click(button(p.idea.box, "Change it"));
  assert.equal(p.box().value, TEXT);
  assert.ok(button(p.idea.box, "Save").disabled, "nothing changed");
  p.box().value = `${TEXT} More `;
  p.box().listeners.input();
  click(button(p.idea.box, "Save"), false);
  assert.deepEqual(p.did, [], "a click he didn't make counted");
  p.idea.set(data({ text: "somebody else's", sha: "b".repeat(64) }));
  assert.equal(p.box().value, `${TEXT} More `, "what he was writing was replaced");
  click(button(p.idea.box, "Save"));
  click(button(p.idea.box, "Save"));
  assert.deepEqual(p.did, [["idea_save", { text: `${TEXT} More `, was: "a".repeat(64) }]]);
  assert.ok(p.idea.done("idea_save", false, "Nothing was saved.") && p.box(), "his words went with the refusal");
  assert.match(seen(p.idea.box), /Nothing was saved\./);
  assert.ok(!p.idea.done("idea_save", true, "x") && !p.idea.done("plan", true, "x"), "it took another button's answer");
});

test("what's open is a quiet list he can answer, or not, and an answer he began stays", () => {
  const p = page(data({ open: OPEN, heading: "Still open (1)", state: "Still reading.", again: true }));
  assert.match(seen(p.idea.box), /Still open \(1\)/);
  assert.ok(!byClass(p.idea.box, "idea-open").open && !p.box(), "it asked him something by itself");
  byClass(p.idea.box, "idea-open").open = true;
  assert.match(seen(p.idea.box), /How many days does a long trip add\?\|From: “It adds a few days”/);
  click(button(p.idea.box, "Answer it"));
  assert.ok(button(p.idea.box, "Save as my decision").disabled);
  p.box().value = "3 seconds";
  p.box().listeners.input();
  p.idea.set(data({ open: OPEN, heading: "Still open (1)" }));
  assert.equal(p.box().value, "3 seconds");
  click(button(p.idea.box, "Save as my decision"));
  assert.deepEqual(p.did, [["idea_answer", { id: "p1", text: "3 seconds" }]]);
  assert.ok(p.idea.done("idea_answer", true, "Decided."));
  p.idea.set(data());
  assert.ok(byClass(p.idea.box, "idea-open").hidden && !p.box());
});

test("a first idea, one that can't be read, how it was before, and a tab that can't press anything", async () => {
  const none = page(data({ text: "", sha: "" }));
  assert.match(seen(none.idea.box), /You haven't written it\.\|Write it down/);
  const bad = page(data({ text: "", wrong: "It isn't plain text." }));
  assert.ok(seen(bad.idea.box).includes("It isn't plain text.") && !button(bad.idea.box, "Write it down"), "a press would write over a file nobody could read");
  const asked = [];
  const p = page(data({ earlier: [{ commit: "c1", when: "May 2" }], again: true, state: "It couldn't be listed." }), async (path) => { asked.push(path); return { text: `before ${EVIL}` }; });
  byClass(p.idea.box, "idea-before").open = true;
  click(button(p.idea.box, "May 2"));
  await new Promise((r) => { setTimeout(r); });
  assert.deepEqual(asked, ["/api/idea?commit=c1"]);
  assert.match(seen(p.idea.box), /before <img/);
  click(button(p.idea.box, "Try again"));
  assert.deepEqual(p.did, [["idea_look", {}]]);
  p.idea.setEnabled({ live: false });
  assert.ok(button(p.idea.box, "Change it").disabled);
});
