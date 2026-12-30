// The Versions page (commit 25a): the conversation, the buttons, and nothing the server didn't send. Run by tests/web/test_js.py.
import { test } from "node:test";
import assert from "node:assert/strict";

import { createVersions } from "../../../src/daedalus/web/static/versions.js";
import { createAdded } from "../../../src/daedalus/web/static/items.js";
import { all, button, byClass, click, fakeDoc, find, seen } from "./fakedom.mjs";

const WORDS = { page: "Versions", name: "Version control", about: "only here", asked: "Version control asked the orchestrator:", answered: "The orchestrator:", finished: "Finished work",
  add: "Add it when it passes, then tell me", ask: "Ask me first", hint: "Say what you want", send: "Send", facts: "What the records say", technical: "Every step", open: "Open it",
  busy: "Working on it", needs: "Yours to say", none: "Nothing yet", empty: "Nothing said yet", tree: "Tree", keys: "Keys", list: "List", fewer: "Show less", earlier: "Earlier",
  project: "Your project", now: "Now", from: "left after", back: "came in at", checked: "What was checked", parts: "Finished so far", where: "Where it is" };
const line = (id, who, text, more = {}) => ({ id, who, text, at: "", facts: [], link: "", line: "", technical: "", buttons: [], ...more });
const work = (key, title, more = {}) => ({ key, title, state: "building", said: "Being built", tone: "", from: 0, to: null, parts: [], ...more });
const point = (key, title, what = "work") => ({ key, what, title, day: "December 2" });
const TREE = { points: [point("start", "Project started", "start")], works: [work("plan:1", "Saved trips")] };
const PAGE = { finished: "add", starters: ["What changed this week?"], busy: false, needs: [], tree: TREE,
  said: [line("1", "him", "add it")], words: WORDS };
const ITEM = { key: "plan:9", title: "Rider accounts", said: "Ready to add", tone: "good", about: "Riders can sign up.", parts: [], notes: ["Shall I add it?"], checks: [{ ok: true, text: "All 9 tests pass" }],
  buttons: [{ label: "Add it", do: "add", args: { keys: ["plan:9"], given: "seen" } }, { label: "Have it changed", do: "change", args: { ref: "accounts-v1" } }, { label: "See the question", do: "open", args: { where: "decisions" } }] };

const NEEDS = { ...PAGE, needs: [{ key: "plan:9", title: "Rider accounts" }], tree: { ...TREE, works: [work("plan:9", "Rider accounts", { state: "ready", said: "Ready to add", tone: "good" })] } };

async function page(first = PAGE, can = true, item = ITEM, still = { matches: false }) {
  const doc = fakeDoc(), box = doc.createElement("main"), sent = [], acts = [], opened = [], asked = [], now = { data: first };
  box.querySelectorAll = (tag) => all(box, (e) => e.tag === tag);
  const v = createVersions({ doc, box, still, open: (where) => opened.push(where), api: async (path) => {
    if (!path.startsWith("/api/version_item")) return structuredClone(now.data);
    asked.push(decodeURIComponent(path.split("key=")[1]));
    return { item: structuredClone(item) };
  }, act: (n, a) => acts.push([n, a]), send: (m) => { sent.push(m); return true; } });
  v.setEnabled(can);
  v.show(true);
  await new Promise((r) => setTimeout(r, 0));
  const again = async (data) => {
    now.data = data;
    v.show(true);
    await new Promise((r) => setTimeout(r, 0));
  };
  return { box, sent, acts, opened, asked, v, again, field: find(box, (e) => e.tag === "input"), form: find(box, (e) => e.tag === "form"), pick: find(box, (e) => e.tag === "select") };
}

test("a button sends exactly what the server put on it, and a plan's own action goes its own way", async () => {
  const p = await page(NEEDS);
  assert.deepEqual(p.asked, ["plan:9"], "it doesn't open on what needs him");
  click(button(p.box, "Add it"), false);
  assert.deepEqual(p.sent, [], "a click nobody made did something");
  click(button(p.box, "Add it"));
  click(button(p.box, "Have it changed"));
  assert.deepEqual(p.sent, [{ type: "versions_press", do: "add", args: { keys: ["plan:9"], given: "seen" } }]);
  assert.deepEqual(p.acts, [["change", { ref: "accounts-v1" }]]);
  click(button(p.box, "See the question"));
  assert.deepEqual(p.opened, [{ where: "decisions" }]);
  assert.match(seen(byClass(p.box, "v-panel")), /^Rider accounts\|Ready to add\|Riders can sign up\.\|Shall I add it\?\|What was checked\|All 9 tests pass/);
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

test("everything said is text, and only a copy on this machine gets a link", async () => { // break 25b/5 target; fakedom throws on any HTML
  const evil = '<img src=x onerror="alert(1)">';
  const p = await page({ ...PAGE, needs: [{ key: "k", title: evil }], tree: { points: [point("start", evil)], works: [work("k", evil, { said: evil, parts: [evil] })] }, said: [
    line("1", "asked", evil), line("2", "answered", evil), line("3", "it", evil, { facts: [evil], technical: evil, line: evil }),
    line("4", "it", "a", { link: "http://127.0.0.1:5173" }), line("5", "it", "b", { link: "https://example.com" }), line("6", "it", "c", { link: "http://127.0.0.1.example.com:80" }),
    line("7", "it", "d", { link: "javascript:alert(1)" })] }, true, { ...ITEM, title: evil, said: evil, about: evil, notes: [evil], checks: [{ ok: true, text: evil }], parts: [evil], line: evil, buttons: [{ label: evil, do: "add", args: {} }] });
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

test("the tree is one stop for the keyboard: the arrows go along it, and Enter picks", async () => {
  const p = await page({ ...PAGE, tree: { points: [point("start", "Project started", "start"), point("did:1", "Fares"), point("did:2", "Maps")], works: [work("plan:1", "Fares", { state: "in", said: "In the project", to: 1 })] } });
  const nodes = () => all(byClass(p.box, "v-tree"), (e) => e.getAttribute("role") === "button"), at = () => nodes().filter((e) => e.getAttribute("tabindex") === "0");
  const key = (k) => at()[0].listeners.keydown({ key: k, isTrusted: true, preventDefault() {} });
  assert.equal(nodes().length, 4);
  assert.deepEqual(at().map((e) => e.getAttribute("aria-label")), ["Maps, December 2"], "it doesn't open on the newest");
  key("ArrowLeft");
  assert.deepEqual(at().map((e) => e.getAttribute("aria-label")), ["Fares, December 2"]);
  assert.equal(p.asked.length, 1, "moving along it asks for nothing");
  key("Home");
  key("ArrowRight");
  assert.deepEqual(at().map((e) => e.getAttribute("aria-label")), ["Fares: In the project"]);
  key("Enter");
  await new Promise((r) => setTimeout(r, 0));
  assert.deepEqual(p.asked, ["did:2", "plan:1"]);
  assert.equal(at()[0].getAttribute("aria-pressed"), "true");
  assert.deepEqual(all(byClass(p.box, "v-list"), (e) => e.tag === "li").map((e) => e.textContent), ["Maps, December 2", "Fares: In the project. came in at Fares, December 2", "Fares, December 2", "Project started, December 2"]);
});

test("what comes in draws itself back into the project, once, and not with reduced motion", async () => {
  const after = { ...PAGE, tree: { points: [...TREE.points, point("did:1", "Saved trips")], works: [work("plan:1", "Saved trips", { state: "in", said: "In the project", to: 1 })] } };
  const p = await page();
  assert.ok(!byClass(p.box, "v-grow"));
  await p.again(after);
  assert.ok(byClass(p.box, "v-grow"), "it isn't drawn back in");
  await p.again({ ...after, tree: { ...after.tree, points: [...after.tree.points, point("did:2", "Maps")] } });
  assert.ok(!byClass(p.box, "v-grow"), "it's drawn in again each time something else changes");
  const quiet = await page(PAGE, true, ITEM, { matches: true });
  await quiet.again(after);
  assert.ok(!byClass(quiet.box, "v-grow"));
});

test("a long history shows the last twelve additions and everything unfinished, and Earlier opens the rest", async () => {
  const points = [point("start", "Project started", "start")], works = [work("plan:old", "Still at it")];
  for (let i = 1; i <= 30; i += 1) {
    points.push(point(`did:${i}`, `Thing ${i}`));
    works.push(work(`plan:${i}`, `Thing ${i}`, { state: "in", said: "In the project", from: i - 1, to: i }));
  }
  const p = await page({ ...PAGE, tree: { points, works } }), labels = () => all(byClass(p.box, "v-tree"), (e) => e.getAttribute("role") === "button").map((e) => e.getAttribute("aria-label"));
  assert.equal(labels().length, 1 + 12 + 12 + 1);
  assert.ok(labels().includes("Earlier") && labels().includes("Still at it: Being built") && !labels().includes("Thing 3: In the project"));
  const earlier = find(p.box, (e) => e.getAttribute("aria-label") === "Earlier");
  earlier.listeners.click({ isTrusted: true });
  assert.equal(labels().length, 62);
  click(button(p.box, "Show less"));
  assert.equal(labels().length, 26);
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

test("what changed the page has See it, and it's opened from there (commit 26a)", () => {
  const seenAt = [], rows = createAdded(fakeDoc(), { act: () => {}, see: (a) => seenAt.push(a) });
  rows.setEnabled(true);
  rows.update([{ id: "7", title: "A", note: "n", button: "Take it out", see: { label: "See it", args: { keys: ["plan:1"] } } }, { id: "8", title: "B", note: "n", button: "Take it out", see: null }], { got_it: "Got it" });
  assert.equal(all(rows.body, (e) => e.textContent === "See it" && e.type === "button").length, 1);
  click(button(rows.body, "See it"));
  assert.deepEqual(seenAt, [{ keys: ["plan:1"] }]);
});

test("when he's asked which one he means, none of them stands out (commit 25e)", async () => {
  const two = [{ label: "Saved trips", do: "add", args: { keys: ["plan:1"] } }, { label: "Night mode", do: "add", args: { keys: ["plan:2"] } }];
  const p = await page({ ...PAGE, said: [line("1", "it", "Which one should I add?", { buttons: two, which: true })] });
  assert.deepEqual(["Saved trips", "Night mode"].map((n) => button(p.box, n).className), ["btn", "btn"], "break 6: one of them looks suggested");
  const one = await page({ ...PAGE, said: [line("1", "it", "Do you mean this?", { buttons: two.slice(0, 1), which: false })] });
  assert.equal(button(one.box, "Saved trips").className, "btn go");
});

test("in a window made narrower it still shows Now, unless he looked elsewhere himself (commit 25e)", async () => {
  const p = await page(), stage = byClass(p.box, "v-tree");
  const width = Number(find(stage, (e) => e.tag === "svg").attrs?.width || 0);
  Object.assign(stage, { clientWidth: 900, scrollWidth: Math.max(width, 900), scrollLeft: 0 });
  stage.listeners.scroll?.();
  Object.assign(stage, { clientWidth: 300, scrollWidth: 900 }); // the window is narrower now, and nobody scrolled
  p.v.fit();
  assert.ok(stage.scrollLeft > 0, "break 7: Now is out of sight");
  Object.assign(stage, { scrollLeft: 0, scrollWidth: 900 });
  stage.listeners.scroll();
  p.v.fit();
  assert.equal(stage.scrollLeft, 0, "it took him away from what he was looking at");
});
