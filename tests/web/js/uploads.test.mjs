// Adding files on the workspace (commit 21c). Run by test_js.py.
import { test } from "node:test";
import assert from "node:assert/strict";

import { createUploads, postFile } from "../../../src/daedalus/web/static/uploads.js";
import { fakeDoc } from "./fakedom.mjs";

function page(can = { live: true, actions: true }, send = async () => ({ ok: true })) {
  const el = fakeDoc();
  const at = { doc: { listeners: {}, addEventListener(n, fn) { this.listeners[n] = fn; } }, can, said: [], sent: [], order: [] };
  at.hint = el.createElement("div");
  at.hint.hidden = true;
  at.up = createUploads({ doc: at.doc, hint: at.hint, button: el.createElement("button"), input: el.createElement("input"), can: () => at.can,
    ready: async () => at.order.push("window"),
    say(text) {
      const i = at.said.push(text) - 1;
      return (now) => { at.said[i] = now; };
    },
    async send(file, progress) {
      at.order.push(`${file.name} starts`);
      progress(0.5);
      const got = await send(file);
      at.order.push(`${file.name} ends`);
      at.sent.push(file.name);
      return got;
    } });
  at.fire = (name, files, types = ["Files"]) => {
    let stopped = false;
    at.doc.listeners[name]({ dataTransfer: { types, files }, preventDefault() { stopped = true; } });
    return stopped;
  };
  return at;
}
const F = (name) => ({ name });

test("files dropped anywhere go one at a time, and the orchestrator's window opens first to show how it went", async () => {
  const p = page(undefined, async (f) => { await null; return f.name === "b.exe" ? { ok: false, error: "can't add .exe" } : { ok: true }; });
  p.fire("dragenter", []);
  assert.equal(p.hint.hidden, false);
  assert.equal(p.fire("dragover", []), true);
  assert.equal(p.fire("drop", [F("a.md"), F("b.exe")]), true, "or the browser would open the file itself");
  assert.equal(p.hint.hidden, true);
  await p.up.add([]);
  assert.deepEqual(p.order, ["window", "a.md starts", "a.md ends", "b.exe starts", "b.exe ends"]);
  assert.deepEqual(p.said, ["Sent a.md", "b.exe wasn't added: can't add .exe"]);
  assert.equal(p.fire("drop", [], ["text/plain"]), false, "dragged text isn't a file");
});

test("a tab that can't act sends nothing, and says why", async () => {
  const busy = page({ live: true, actions: false });
  busy.fire("dragenter", []);
  assert.equal(busy.hint.hidden, true);
  await busy.up.add([F("a.md")]);
  const other = page({ live: false, actions: false });
  await other.up.add([F("a.md")]);
  assert.deepEqual([busy.sent, other.sent], [[], []], "it was sent from a tab that can't act");
  assert.deepEqual([busy.said, other.said], [["a.md wasn't sent: wait until what's running has finished."], ["a.md wasn't sent: this tab doesn't have the session."]]);
});

test("the request carries the token and one file, to the endpoint that checks it", async () => {
  const made = { headers: {}, form: [], listeners: {}, upload: { addEventListener() {} }, status: 413, responseText: '{"error": "too big"}',
    open(...a) { this.opened = a; }, setRequestHeader(k, v) { this.headers[k] = v; },
    addEventListener(n, fn) { this.listeners[n] = fn; }, send(form) { this.body = form; this.listeners.load(); } };
  const got = await postFile(() => made, () => ({ parts: [], append(...a) { this.parts.push(a); } }), () => "T")(F("a.md"), () => {});
  assert.deepEqual(made.opened, ["POST", "/api/upload"]);
  assert.deepEqual(made.headers, { Authorization: "Bearer T" });
  assert.deepEqual(made.body.parts, [["file", { name: "a.md" }, "a.md"]]);
  assert.deepEqual(got, { ok: false, error: "too big" });
});
