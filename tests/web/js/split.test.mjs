// The divider (commit 20.0). Break 7's target: storage that throws never keeps the window from opening. Run by test_js.py.
import { test } from "node:test";
import assert from "node:assert/strict";

import { KEY, clampShare, initSplit, loadShare, moved } from "../../../src/daedalus/web/static/split.js";
import { fakeDoc } from "./fakedom.mjs";

const page = (getStorage) => {
  const doc = Object.assign(fakeDoc(), { adoptedStyleSheets: [] });
  const css = [];
  const win = { CSSStyleSheet: class { replaceSync(t) { css.push(t); } } };
  const grip = doc.createElement("button");
  const box = { getBoundingClientRect: () => ({ left: 100, width: 1000 }) };
  return { css, grip, split: initSplit({ doc, win, box, grip, getStorage }) };
};
const kept = (start) => { const m = new Map(start ? [[KEY, start]] : []); return { getItem: (k) => m.get(k) ?? null, setItem: (k, v) => m.set(k, v), m }; };

test("it stays between 30 and 70, and is remembered", () => {
  assert.deepEqual([clampShare(10), clampShare(90), clampShare("x"), moved(50, "ArrowLeft"), moved(69, "ArrowRight"), moved(50, "a")], [30, 70, 50, 47, 70, null]);
  const s = kept("62");
  const p = page(() => s);
  assert.equal(p.split.share(), 62);
  p.grip.listeners.pointerdown({ preventDefault() {}, pointerId: 1 });
  p.grip.listeners.pointermove({ clientX: 500 });
  p.grip.removeEventListener = () => {};
  p.grip.listeners.pointerup();
  assert.deepEqual([p.split.share(), s.m.get(KEY), p.css.at(-1)], [40, "40", ":root { --share: 40%; }"]);
  p.grip.listeners.keydown({ key: "ArrowRight", preventDefault() {} });
  assert.equal(s.m.get(KEY), "43");
  p.grip.listeners.dblclick();
  assert.equal(p.split.share(), 50);
});

test("storage that throws means half and half, and it still works", () => {
  for (const broken of [() => { throw new Error("blocked"); }, () => ({ getItem() { throw new Error("no"); }, setItem() { throw new Error("no"); } })]) {
    assert.equal(loadShare(broken), 50);
    let p;
    assert.doesNotThrow(() => { p = page(broken); }, "the window doesn't open");
    p.grip.listeners.keydown({ key: "ArrowLeft", preventDefault() {} });
    assert.equal(p.split.share(), 47);
  }
});
