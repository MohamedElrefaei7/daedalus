// The Versions page (commit 25a): the conversation, the buttons, and nothing the server didn't send. Run by tests/web/test_js.py.
import { test } from "node:test";
import assert from "node:assert/strict";

import { createVersions } from "../../../src/daedalus/web/static/versions.js";
import { createAdded } from "../../../src/daedalus/web/static/items.js";
import { all, button, byClass, click, fakeDoc, find, seen } from "./fakedom.mjs";

const WORDS = { page: "Versions", name: "Version control", about: "only here", asked: "Version control asked the orchestrator:", answered: "The orchestrator:", finished: "Finished work",
  add: "Add it when it passes, then tell me", ask: "Ask me first", hint: "Say what you want", send: "Send", facts: "What the records say", technical: "Every step", open: "Open it",
  busy: "Working on it", needs: "Yours to say", all: "Everything", none: "Nothing yet", empty: "Nothing said yet" };
const line = (id, who, text, more = {}) => ({ id, who, text, at: "", facts: [], link: "", line: "", technical: "", buttons: [], ...more });
const PAGE = { finished: "add", starters: ["What changed this week?"], busy: false, needs: [], works: [{ key: "plan:1", title: "Saved trips", state: "Being built", tone: "" }],
  said: [line("1", "him", "add it")], words: WORDS };
const NEED = { key: "plan:9", title: "Rider accounts", text: "Rider accounts is finished and ready to add. Shall I add it?", checks: [{ ok: true, text: "All 9 tests pass" }],
  buttons: [{ label: "Add it", do: "add", args: { keys: ["plan:9"], given: "seen" } }, { label: "Have it changed", do: "change", args: { ref: "accounts-v1" } }] };

async function page(first = PAGE, can = true) {
  const doc = fakeDoc(), box = doc.createElement("main"), sent = [], acts = [], now = { data: first };
  box.querySelectorAll = (tag) => all(box, (e) => e.tag === tag);
  const v = createVersions({ doc, box, api: async () => structuredClone(now.data), act: (n, a) => acts.push([n, a]), send: (m) => { sent.push(m); return true; } });
  v.setEnabled(can);
  v.show(true);
  await new Promise((r) => setTimeout(r, 0));
  const again = async (data) => {
    now.data = data;
    v.show(true);
    await new Promise((r) => setTimeout(r, 0));
  };
  return { box, sent, acts, v, again, field: find(box, (e) => e.tag === "input"), form: find(box, (e) => e.tag === "form"), pick: find(box, (e) => e.tag === "select") };
}

test("a button sends exactly what the server put on it, and a plan's own action goes its own way", async () => {
  const p = await page({ ...PAGE, needs: [NEED] });
  click(button(p.box, "Add it"), false);
  assert.deepEqual(p.sent, [], "a click nobody made did something");
  click(button(p.box, "Add it"));
  click(button(p.box, "Have it changed"));
  assert.deepEqual(p.sent, [{ type: "versions_press", do: "add", args: { keys: ["plan:9"], given: "seen" } }]);
  assert.deepEqual(p.acts, [["change", { ref: "accounts-v1" }]]);
  assert.match(seen(p.box), /Yours to say\|Rider accounts\|Rider accounts is finished and ready to add\. Shall I add it\?\|All 9 tests pass/);
});

test("what he types and a starter are sent as his words, once, and a tab that only watches sends nothing", async () => {
  const p = await page();
  p.field.value = "  lose the map thing ";
  p.form.listeners.submit({ preventDefault() {} });
  p.form.listeners.submit({ preventDefault() {} });
  click(button(p.box, "What changed this week?"));
  assert.deepEqual(p.sent.map((m) => m.text), ["lose the map thing", "What changed this week?"]);
  p.v.setEnabled(false);
  p.field.value = "add everything";
  p.form.listeners.submit({ preventDefault() {} });
  assert.equal(click(button(p.box, "What changed this week?")), undefined);
  assert.equal(p.sent.length, 2);
  assert.ok(p.pick.disabled && p.field.disabled);
});

test("the switch is his: only his own change of it is sent", async () => {
  const p = await page();
  assert.equal(p.pick.value, "add");
  p.pick.value = "ask";
  p.pick.listeners.change({ isTrusted: false });
  assert.deepEqual(p.acts, []);
  p.pick.listeners.change({ isTrusted: true });
  assert.deepEqual(p.acts, [["finished", { value: "ask" }]]);
});

test("everything said is text, and only a copy on this machine gets a link", async () => { // fakedom throws on any HTML
  const evil = '<img src=x onerror="alert(1)">';
  const p = await page({ ...PAGE, needs: [{ ...NEED, title: evil, text: evil }], works: [{ key: "k", title: evil, state: evil, tone: "" }], said: [
    line("1", "asked", evil), line("2", "answered", evil), line("3", "it", evil, { facts: [evil], technical: evil, line: evil }),
    line("4", "it", "a", { link: "http://127.0.0.1:5173" }), line("5", "it", "b", { link: "https://example.com" }), line("6", "it", "c", { link: "http://127.0.0.1.example.com:80" }),
    line("7", "it", "d", { link: "javascript:alert(1)" })] });
  assert.equal(all(p.box, (e) => ["img", "script"].includes(e.tag)).length, 0);
  assert.deepEqual(all(p.box, (e) => e.tag === "a").map((a) => a.href), ["http://127.0.0.1:5173"]);
  assert.equal(seen(p.box).split("Version control asked the orchestrator:").length, 2, "who asked whom isn't shown");
  assert.ok(!seen(p.box).includes("What the records say|<img"), "the records are open before he asks for them");
});

test("a new message leaves the ones he's reading alone", async () => {
  const p = await page({ ...PAGE, said: [line("1", "it", "one", { facts: ["a fact"] })] });
  const one = byClass(p.box, "v-it"), more = byClass(p.box, "v-more");
  more.open = true;
  await p.again({ ...PAGE, said: [line("1", "it", "one", { facts: ["a fact"] }), line("2", "it", "two")], busy: true });
  assert.ok(byClass(p.box, "v-it") === one && one.moves === 0 && more.open, "it was drawn again under him");
  assert.match(seen(p.box), /two\|Working on it/);
});

test("what was added by his standing setting can be taken out from its row, and seen", () => {
  const acts = [], rows = createAdded(fakeDoc(), { act: (n, a) => acts.push([n, a]) });
  rows.setEnabled(true);
  assert.equal(rows.update([{ id: "7", title: "Fares was added to your project", note: "All 9 tests pass", button: "Take it out" }], { got_it: "Got it" }), 1);
  assert.deepEqual(rows.shown(), ["added:7"]);
  assert.match(seen(rows.body), /Fares was added to your project\|All 9 tests pass/);
  click(button(rows.body, "Take it out"));
  click(button(rows.body, "Take it out"));
  assert.deepEqual(acts, [["take_out", { id: "7" }]], "pressed twice, it goes out twice");
});
