// A tool call in the chat (commit 16e): one line, the server's sentence and mark, the raw call collapsed and
// always text. Run by tests/web/test_js.py with `node --test`, only when Node is installed.
import { test } from "node:test";
import assert from "node:assert/strict";

import { toolLine } from "../../../src/daedalus/web/static/chatlines.js";

function fakeDoc() {
  const make = (tag) => ({
    tag, className: "", children: [], dataset: {}, listeners: {}, attrs: {}, hidden: false, type: "", title: "",
    _text: "",
    append(...kids) { this.children.push(...kids); },
    setAttribute(k, v) { this.attrs[k] = v; },
    addEventListener(name, fn) { this.listeners[name] = fn; },
    get textContent() { return this._text + this.children.map((c) => c.textContent).join(""); },
    set textContent(v) { this._text = String(v); this.children = []; },
    set innerHTML(_v) { throw new Error("a tool line never sets innerHTML"); },
  });
  return { createElement: make };
}

const LINT = {
  label: "→ act lint", ok: true, detail: "", output: [], text: "Ran lint: 5 errors, 4 warnings", mark: "•",
  args: '{"command": "lint"}', result: '{"output": "<img src=x onerror=alert(1)> errors (5)"}',
};

test("bad news isn't failure: lint with findings is a • line, never ✗", () => {
  const v = toolLine(fakeDoc(), LINT);
  assert.equal(v.box.className, "tool-line bad-news");
  assert.equal(v.box.children[0].textContent, "▸•Ran lint: 5 errors, 4 warnings");
  const failed = toolLine(fakeDoc(), { ...LINT, ok: false, mark: "✗", text: "Read x: failed", detail: "refused: rule 8" });
  assert.equal(failed.box.className, "tool-line failed");
  assert.equal(failed.box.children[1].textContent, "refused: rule 8");
});

test("the raw call is collapsed by default, and it's text: markup stays characters", () => {
  const v = toolLine(fakeDoc(), LINT);
  assert.equal(v.raw.hidden, true, "collapsed by default");
  assert.equal(v.chev.attrs["aria-expanded"], "false");
  assert.ok(v.raw.textContent.includes("<img src=x onerror=alert(1)> errors (5)"), "the result as characters");
  v.chev.listeners.click();
  assert.equal(v.raw.hidden, false);
  assert.equal(v.chev.textContent, "▾");
});
