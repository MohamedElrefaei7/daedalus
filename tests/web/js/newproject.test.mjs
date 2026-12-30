// "New project" (commit 26b): what will be made is said first, only his own press makes it, and his idea goes as he wrote it. Run by test_js.py.
import { test } from "node:test";
import assert from "node:assert/strict";

import { createNewProject } from "../../../src/daedalus/web/static/newproject.js";
import { button, fakeDoc, find, seen } from "./fakedom.mjs";

const WORDS = { title: "New project", name: "Name", place: "Where it goes", idea: "Your idea", idea_note: "note", frontend: "Also Frontend", makes: "What will be made", add: "Make it", cancel: "Cancel",
  not_text: "Not a text file", too_long: "Too long", making: "Making it…" };
const tick = () => new Promise((r) => setImmediate(r));
const nameOf = (q) => decodeURIComponent(/name=([^&]*)/.exec(q)?.[1] || "");

async function page(answer = (q) => ({ place: `~/code/${nameOf(q)}`, makes: ["The folder"], wrong: "" })) {
  const doc = fakeDoc();
  const sent = [];
  const asked = [];
  const timers = [];
  const dialog = { open: false, showModal() { this.open = true; }, close() { this.open = false; } };
  const f = createNewProject({ doc, dialog, live: () => true, act: (name, args) => { sent.push([name, args]); return `r${sent.length}`; },
    api: async (path) => { asked.push(path); return { words: WORDS, most: 50, ...(path === "/api/newproject" ? { place: "", makes: [], wrong: "" } : answer(path)) }; },
    later: (fn) => timers.push(fn), forget() { timers.length = 0; } });
  await f.open();
  const at = (id) => find(f.form, (e) => e.id === `project-new-${id}`);
  // a text box makes one line end of every kind, like the real one
  let kept = "";
  Object.defineProperty(at("idea"), "value", { get: () => kept, set: (v) => { kept = v.replace(/\r\n?/g, "\n"); } });
  return { f, sent, asked, dialog, at, add: () => button(f.form, "Make it"), said: () => seen(f.form),
    type(id, text) { at(id).value = text; at(id).listeners.input(); },
    async look() { for (const t of timers.splice(0)) await t(); await tick(); },
    submit: (isTrusted = true) => f.form.listeners.submit({ isTrusted, preventDefault() {} }) };
}

test("★ nothing is made before he has seen what will be, and only by his own press", async () => {
  const p = await page();
  assert.ok(p.add().disabled && !find(p.f.form, (e) => e.type === "checkbox").checked, "Frontend is his to add");
  p.type("name", "Atlas");
  p.submit();
  assert.deepEqual(p.sent, []);
  await p.look();
  assert.ok(p.said().includes("The folder") && p.at("place").value === "~/code/Atlas" && !p.add().disabled);
  p.submit(false);
  assert.deepEqual(p.sent, [], "a script sent it");
  p.submit();
  p.submit();
  assert.deepEqual(p.sent, [["project_new", { name: "Atlas", place: "~/code/Atlas", idea: "", frontend: false }]]);
  assert.ok(p.f.done({ id: "r1", ok: true }, "") && !p.dialog.open && !p.f.done({ id: "r1", ok: true }, ""));
});

test("the place follows the name until he writes one himself", async () => {
  const p = await page();
  p.type("name", "a");
  await p.look();
  p.type("place", "/other/b");
  p.type("name", "c");
  await p.look();
  assert.equal(p.at("place").value, "/other/b");
  assert.ok(p.asked.at(-1).includes(encodeURIComponent("/other/b")));
});

test("★ a dropped file is his idea to the letter, and what isn't text never gets in", async () => {
  const p = await page();
  const file = (name, bytes) => ({ name, size: bytes.length, arrayBuffer: async () => bytes });
  const text = "﻿teh idea\r\n\r\n“x”  \r\n";
  p.type("name", "Atlas");
  await p.f.take(file("idea.md", new TextEncoder().encode(text)));
  await p.look();
  p.submit();
  assert.equal(p.sent[0][1].idea, text);
  const q = await page();
  for (const [name, bytes, why] of [["a.png", [1, 2], "Not a text file"], ["a.md", [0xff, 0xfe, 0], "Not a text file"], ["a.txt", new Uint8Array(500), "Too long"]]) {
    await q.f.take(file(name, new Uint8Array(bytes)));
    assert.ok(q.at("idea").value === "" && q.said().includes(why), name);
  }
});

test("what's wrong is said, and it can be tried again", async () => {
  const p = await page((q) => ({ place: "~/code/x", makes: [], wrong: nameOf(q) === "alpha" ? "There's already a project called alpha." : "" }));
  p.type("name", "alpha");
  await p.look();
  assert.ok(p.add().disabled && p.said().includes("already a project"));
  p.type("name", "x");
  await p.look();
  p.submit();
  assert.ok(p.f.done({ id: "r1", ok: false }, "Something is there now") && p.dialog.open && p.said().includes("Something is there now"));
  await p.look();
  p.submit();
  assert.equal(p.sent.length, 2);
});
