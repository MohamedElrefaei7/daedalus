// The note drawer (commit 21): Mark as checked is his click, on the text he was shown. Run by test_js.py.
import { test } from "node:test";
import assert from "node:assert/strict";

import { initDrawer } from "../../../src/daedalus/web/static/drawer.js";
import { button, click, fakeDoc } from "./fakedom.mjs";

const NOTE = { ref: "alpha:concepts/rows.md", html: "", obsidian: null, unchecked: { text: "Backend wrote or changed this note.", button: "Mark as checked", seen: "abc" } };

function open(answers, live = true) {
  const doc = fakeDoc(), ids = {}, marked = [], undone = [];
  doc.getElementById = (id) => (ids[id] ||= doc.createElement("div"));
  doc.addEventListener = () => {};
  Object.defineProperty(doc.getElementById("drawer-body"), "innerHTML", { set() {} }); // the server's rendering
  const openNote = initDrawer({ doc, win: { location: {} }, api: async () => answers.shift(), mark: (...a) => live && !!marked.push(a), undo: (id) => live && !!undone.push(id) });
  return { openNote, box: doc.getElementById("drawer-unchecked"), marked, undone };
}

test("Mark as checked says which text he was shown, and only a real click sends it", async () => {
  const d = open([NOTE, { ...NOTE, unchecked: null }]);
  await d.openNote(NOTE.ref);
  assert.equal(d.box.hidden, false);
  const b = button(d.box, "Mark as checked");
  click(b, false);
  assert.deepEqual(d.marked, [], "a script pressed it");
  click(b);
  assert.deepEqual(d.marked, [[NOTE.ref, "abc"]]);
  assert.ok(b.disabled);
  await d.openNote.again();
  assert.ok(d.box.hidden && !button(d.box, "Mark as checked"), "it still offers what he did");
});

test("a tab without the session marks nothing", async () => {
  const d = open([NOTE], false);
  await d.openNote(NOTE.ref);
  click(button(d.box, "Mark as checked"));
  assert.equal(button(d.box, "Mark as checked").disabled, false);
});

test("Undo takes back the agent's last write, and says so when it can't", async () => {
  const d = open([{ ...NOTE, unchecked: null, undo: { id: "w1", text: "Backend made the last change.", button: "Undo" } }]);
  await d.openNote(NOTE.ref);
  click(button(d.box, "Undo"), false);
  assert.deepEqual(d.undone, []);
  click(button(d.box, "Undo"));
  assert.deepEqual(d.undone, ["w1"]);
  d.openNote.told("It has changed since.");
  assert.match(d.box.textContent, /It has changed since/);
});
