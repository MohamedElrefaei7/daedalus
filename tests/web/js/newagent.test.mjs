// The form that adds an agent (commit 23c): what he sees before he adds it, and that only his own submit sends it. Run by test_js.py.
import { test } from "node:test";
import assert from "node:assert/strict";

import { createNewAgent } from "../../../src/daedalus/web/static/newagent.js";
import { all, button, click, fakeDoc, find, seen } from "./fakedom.mjs";

const WORDS = { title: "Add an agent", name: "Name", good_at: "Good at", folders: "Folders", other: "Another", more: "Add folder", commands: "Commands", add: "Add it", cancel: "Cancel" };
const FORM = { words: WORDS, more: "", no_commands: "", folders: [{ path: "docs", who: "" }, { path: "src", who: "Backend can change it" }],
  commands: [{ name: "pytest", ticked: true }, { name: "mypy", ticked: false }] };
const tick = () => new Promise((r) => setImmediate(r));

async function page(answer = () => ({ wrong: [], surprises: [] })) {
  const doc = fakeDoc();
  const sent = [];
  const asked = [];
  const timers = [];
  const dialog = { open: false, showModal() { this.open = true; }, close() { this.open = false; } };
  const f = createNewAgent({ doc, dialog, live: () => true, act: (name, args) => { sent.push([name, args]); return `r${sent.length}`; },
    api: async (path) => { if (path === "/api/newagent") return FORM; asked.push(path); return answer(path); },
    later: (fn) => timers.push(fn), forget() { timers.length = 0; } });
  await f.open();
  const input = (id) => find(f.form, (e) => e.id === id);
  const box = (value) => find(f.form, (e) => e.type === "checkbox" && e.value === value);
  const p = { f, sent, asked, dialog, input, box, add: () => button(f.form, "Add it"), said: () => seen(find(f.form, (e) => e.className === "said")),
    type(id, text) { input(id).value = text; input(id).listeners.input(); },
    toggle(v) { box(v).checked = !box(v).checked; box(v).listeners.change(); },
    async look() { for (const t of timers.splice(0)) await t(); await tick(); },
    submit: (isTrusted = true) => f.form.listeners.submit({ isTrusted, preventDefault() {} }) };
  return p;
}

test("★ it's sent once, by his own submit, after what he entered was looked at", async () => {
  const p = await page(() => ({ wrong: [], surprises: ["Backend can already change src."] }));
  assert.ok(p.box("pytest").checked && !p.box("mypy").checked && p.add().disabled);
  p.type("new-name", " Docs ");
  p.type("new-good-at", "Guides");
  p.toggle("src");
  p.submit();
  assert.deepEqual(p.sent, [], "sent before what would surprise him was shown");
  await p.look();
  assert.equal(p.said(), "Backend can already change src.");
  p.submit(false);
  assert.deepEqual(p.sent, [], "a script sent it");
  p.submit();
  p.submit();
  assert.deepEqual(p.sent, [["agent_new", { name: "Docs", good_at: "Guides", folders: ["src"], commands: ["pytest"], seen: ["Backend can already change src."] }]]);
  assert.ok(p.f.done({ id: "r1", ok: true }, "") && !p.dialog.open);
  assert.ok(!p.f.done({ id: "r1", ok: true }, ""), "another's answer");
});

test("what's missing keeps Add it off, and is said once he has started", async () => {
  const p = await page(() => ({ wrong: ["Pick at least one folder.", "More"], surprises: [] }));
  p.toggle("pytest");
  await p.look();
  assert.deepEqual([p.add().disabled, p.said()], [true, ""], "it complains before he has typed anything");
  p.type("new-name", "Docs");
  await p.look();
  assert.deepEqual([p.add().disabled, p.said()], [true, "Pick at least one folder."]);
});

test("a folder that isn't there yet can be typed, and Enter adds it to the list, not the agent", async () => {
  const p = await page();
  p.input("new-folder").value = "docs/new/";
  p.input("new-folder").listeners.keydown({ key: "Enter", preventDefault() {} });
  assert.ok(p.box("docs/new").checked && p.input("new-folder").value === "" && p.sent.length === 0);
  p.input("new-folder").value = "docs";
  click(button(p.f.form, "Add folder"));
  assert.equal(all(p.f.form, (e) => e.type === "checkbox" && e.value === "docs").length, 1, "it's there twice");
  await p.look();
  assert.ok(p.asked.at(-1).includes("folders=docs&folders=docs%2Fnew"));
});

test("a refusal is shown, looked at again, and leaves what he typed", async () => {
  let more = [];
  const p = await page(() => ({ wrong: [], surprises: more }));
  p.type("new-name", "Docs");
  await p.look();
  p.submit();
  more = ["Backend can already change docs."];
  p.f.done({ id: "r1", ok: false }, more[0]);
  assert.ok(p.dialog.open && p.input("new-name").value === "Docs" && p.said() === more[0] && p.add().disabled);
  await p.look();
  p.submit();
  assert.deepEqual(p.sent[1][1].seen, more);
});
