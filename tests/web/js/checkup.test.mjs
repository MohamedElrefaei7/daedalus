// The checkup's list (commit 22e): it shows the server's rows as text, and presses go to the server.
import assert from "node:assert/strict";
import { test } from "node:test";
import { createCheckup } from "../../../src/daedalus/web/static/checkup.js";
import { all, click, fakeDoc, find } from "./fakedom.mjs";

const ROWS = [
  { key: "git", agent: "", state: "ok", mark: "✓", text: "git has a commit", how: "", do: "", do_label: "", note: "", owns: "", better: false },
  { key: "lock", agent: "", state: "problem", mark: "✗", text: "There's no <b>uv.lock</b>", how: "It's made", do: "lock", do_label: "Do it", note: "", owns: "", better: false },
  { key: "roles", agent: "backend", state: "note", mark: "·", text: "Backend may write src/**", how: "Change it", do: "", do_label: "", note: "agents/backend.md", owns: "app/**", better: true },
];
const LIST = { heading: "h", again: "Check again", owns_label: "The files", save: "Save", open: "Open its note", stuck: true, rows: ROWS };

function made() {
  const doc = fakeDoc();
  const sent = [];
  const opened = [];
  let changed = 0;
  const c = createCheckup({ doc, act: (name, args) => { sent.push([name, args]); return `id${sent.length}`; }, openNote: (n) => opened.push(n), changed: () => { changed += 1; } });
  const press = (label) => find(c.box, (n) => n.tag === "button" && n.textContent === label);
  return { c, sent, opened, press, changes: () => changed, field: () => find(c.box, (n) => n.tag === "input") };
}
const words = (n) => all(n, () => true).map((e) => e._text).join(" ");

test("each row is text, and a button only asks the server", () => {
  const t = made();
  t.c.setEnabled({ actions: true, live: true });
  t.c.show(LIST);
  assert.ok(words(t.c.box).includes("There's no <b>uv.lock</b>"), "what the server sent isn't shown as text");
  click(t.press("Do it"));
  assert.deepEqual(t.sent, [["setup", { what: "lock" }]]);
  click(t.press("Do it"));
  assert.equal(t.sent.length, 1, "a second press went out while the first was running");
  assert.equal(t.c.done({ id: "someone else's", ok: true, name: "setup" }, ""), false);
  assert.equal(t.c.done({ id: "id1", ok: true, name: "setup" }, "done"), true);
  assert.equal(t.changes(), 1);
  click(t.press("Open its note"));
  assert.deepEqual(t.opened, ["agents/backend.md"]);
});

test("the files proposed for an agent can be edited, and what he typed stays when the list is asked for again", () => {
  const t = made();
  t.c.setEnabled({ actions: true, live: true });
  t.c.show(LIST);
  assert.equal(t.field().value, "app/**");
  t.field().value = "app/** tools/**";
  t.field().listeners.input?.({});
  t.c.show(LIST);
  assert.equal(t.field().value, "app/** tools/**", "what he typed is gone");
  click(t.press("Save"));
  assert.deepEqual(t.sent, [["owns", { agent: "backend", owns: "app/** tools/**" }]]);
});

test("a tab without the session can press nothing", () => {
  const t = made();
  t.c.setEnabled({ actions: false, live: false });
  t.c.show(LIST);
  for (const label of ["Do it", "Save", "Check again"]) assert.equal(t.press(label).disabled, true, label);
  t.c.check();
  assert.deepEqual(t.sent, []);
});
