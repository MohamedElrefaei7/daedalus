// Choosing what Claude sees, on the graph. Run by test_js.py.
import { test } from "node:test";
import assert from "node:assert/strict";

import { chosen, createChooser } from "../../../src/daedalus/web/static/choose.js";
import { indexGraph } from "../../../src/daedalus/web/static/targets.js";
import { button, click, fakeDoc, find } from "./fakedom.mjs";

const file = (id) => ({ id, name: id, off: [0, 0], note: id.includes(":") });
const folder = (id, files, collapsed = false) => ({ id, name: id, collapsed, files: files.map(file) });
const ix = indexGraph({ project: "a", links: [], agents: {}, you: [0, 0], folders: [
  folder("./", ["uv.lock"]), folder("src/", ["src/a.py", "src/b.py"]), folder("src/deep/", ["src/deep/c.py"]),
  folder("big/", ["big/1", "big/2"], true), folder("a:", ["a:CONTEXT.md"]), folder("a:plans/", ["a:plans/p.md"])] });
const SEEN = { button: "Claude sees 1 file", files: { "src/a.py": "You chose it." }, folders: [], now: "1 file, about 9 tokens.", over: false,
  hint: "Click a file.", left: [], pick: null, saved: [{ name: "cli", active: true, text: "2 entries" }] };
const tick = () => new Promise((r) => { setTimeout(r, 0); });

async function chooser(first = SEEN, live = true) {
  const doc = fakeDoc();
  doc.createTextNode = doc.text;
  const at = { sent: [], asked: [], graph: [], seen: first, live };
  const parts = { stage: doc.createElement("div"), see: doc.createElement("button"), bar: doc.createElement("div") };
  const c = createChooser({ doc, ...parts, live: () => at.live, onError: assert.fail,
    act: (name, args) => { at.sent.push([name, args]); return `w${at.sent.length}`; },
    ask: (text) => { at.asked.push(text); return "k1"; }, api: async () => at.seen,
    graph: { setSeen() {}, setChoosing: (on) => at.graph.push(on), toggle: (id) => at.graph.push(id) } });
  await c.refresh();
  return { c, at, ...parts, form: find(parts.bar, (e) => e.tag === "form"), text: () => parts.bar.textContent };
}

test("how much of a file or folder Claude sees", () => {
  const seen = { files: { "src/a.py": "", "src/b.py": "", "uv.lock": "" }, folders: ["big/"] };
  const how = Object.fromEntries(["src/a.py", "src/", "src/deep/", "./", "big/", "a:", "a:plans/"].map((id) => [id, chosen(ix, seen, id)]));
  assert.deepEqual(how, { "src/a.py": "all", "src/": "some", "src/deep/": "", "./": "all", "big/": "all", "a:": "", "a:plans/": "" });
});

test("a press does nothing to the set unless he's choosing", async () => {
  const { c, at, see, bar } = await chooser();
  assert.equal(see.textContent, "Claude sees 1 file");
  assert.equal(c.press(ix, "src/b.py"), false);
  assert.deepEqual(at.sent, [], "a press changed the set while he wasn't choosing");
  click(see);
  assert.equal(see.textContent, "Done");
  assert.equal(bar.hidden, false);
  c.press(ix, "src/b.py");
  c.press(ix, "src/a.py");
  c.press(ix, "src/");
  assert.deepEqual(at.sent, [["context_add", { paths: ["src/b.py"] }], ["context_rm", { paths: ["src/a.py"] }], ["context_add", { paths: ["src/"] }]]);
  c.press(ix, "src/b.py");
  assert.equal(at.sent.length, 3, "a second press waits for the first");
  click(see);
  assert.equal(c.press(ix, "uv.lock"), false);
  assert.equal(at.sent.length, 3);
});

test("a folder too big to draw opens, and its own control adds all of it", async () => {
  const { c, at, see } = await chooser();
  click(see);
  c.press(ix, "big/");
  assert.deepEqual([at.sent, at.graph], [[], [true, "big/"]]);
  c.press(ix, "big/", true);
  assert.deepEqual(at.sent, [["context_add", { paths: ["big/"] }]]);
});

test("the line says what changed and what was left out, in the server's words", async () => {
  const { c, at, see, bar, text } = await chooser();
  click(see);
  assert.match(text(), /1 file, about 9 tokens\. Click a file\./);
  c.press(ix, "src/");
  at.seen = { ...SEEN, now: "3 files.", left: ["Left out of src/: src/.env, because."] };
  assert.equal(c.done({ id: "w1", ok: true, line: "Added src/." }, ""), true);
  await tick();
  assert.match(text(), /Added src\/\. 3 files\./);
  assert.match(text(), /Left out of src\/: src\/\.env/);
  assert.equal(find(bar, (e) => e.tag === "p" && e.className === "warn").hidden, false);
  assert.equal(c.done({ id: "other", ok: true, line: "" }, ""), false);
});

test("the picker: only a real submit asks, Undo undoes that pick, and past the limit it asks first", async () => {
  const { c, at, see, form, bar, text } = await chooser();
  click(see);
  const input = find(form, (e) => e.tag === "input");
  input.value = "the CLI";
  form.listeners.submit({ isTrusted: false, preventDefault() {} });
  assert.deepEqual(at.asked, []);
  form.listeners.submit({ isTrusted: true, preventDefault() {} });
  assert.deepEqual(at.asked, ["the CLI"]);
  assert.match(text(), /Looking for files/);
  assert.equal(input.disabled, true);
  at.seen = { ...SEEN, pick: { id: "p1", waits: false, line: "Added a.py." } };
  c.found({ id: "k1", ok: true, text: "ok", pick: "p1", left_out: "Left out .env: why." });
  await tick();
  assert.match(text(), /Added a\.py\. Left out \.env: why\. 1 file/);
  click(button(bar, "Undo"), false);
  assert.deepEqual(at.sent, []);
  click(button(bar, "Undo"));
  assert.deepEqual(at.sent.pop(), ["context_undo", { id: "p1" }]);
  at.seen = { ...SEEN, pick: { id: "p1", waits: true, line: "Found lots." } };
  await c.refresh();
  assert.equal(button(bar, "Undo"), undefined);
  click(button(bar, "Add them anyway"));
  assert.deepEqual(at.sent.pop(), ["context_pick", { id: "p1", anyway: true }]);
});

test("a change made somewhere else shows, and a saved set takes two presses to delete", async () => {
  const { c, at, see, bar } = await chooser();
  at.seen = { ...SEEN, button: "Claude sees 9 files" };
  await c.refresh();
  assert.equal(see.textContent, "Claude sees 9 files", "the graph didn't follow the set");
  click(see);
  click(button(bar, "Delete"));
  assert.deepEqual(at.sent, []);
  click(button(bar, "Delete cli?"));
  assert.deepEqual(at.sent, [["context_delete", { name: "cli" }]]);
});

test("changes close together: one look at a time, and the last one shows how things are now", async () => {
  const asked = [];
  let answer = null;
  const doc = fakeDoc();
  doc.createTextNode = doc.text;
  const parts = { stage: doc.createElement("div"), see: doc.createElement("button"), bar: doc.createElement("div") };
  const slow = createChooser({ doc, ...parts, live: () => true, onError: assert.fail, act() {}, ask() {}, graph: { setSeen() {}, setChoosing() {} },
    api: () => new Promise((r) => { asked.push(1); answer = (button) => r({ ...SEEN, button, hidden: ["1 name doesn't fit.", "{n} names don't fit."] }); }) });
  slow.refresh();
  slow.refresh();
  slow.refresh();
  assert.equal(asked.length, 1, "each change asked the server at once, three times over");
  answer("Claude sees 1 file");
  await tick();
  assert.deepEqual([parts.see.textContent, asked.length], ["Claude sees 1 file", 2]);
  answer("Claude sees 3 files");
  await tick();
  assert.deepEqual([parts.see.textContent, asked.length], ["Claude sees 3 files", 2]);
  slow.hidden(1204);
  assert.match(parts.bar.textContent, /1,204 names don't fit\./);
  slow.hidden(0);
  assert.equal(find(parts.bar, (e) => e.textContent.includes("don't fit")).hidden ?? true, true);
});
