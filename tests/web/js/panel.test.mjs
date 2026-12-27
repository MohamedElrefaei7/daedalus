// The panel of cards (commit 23b): its rows, and the handle on its top edge. Run by test_js.py.
import { test } from "node:test";
import assert from "node:assert/strict";

import { GRAPH, KEY, LOW, USUAL, createPanel, shape } from "../../../src/daedalus/web/static/panel.js";
import { fakeDoc } from "./fakedom.mjs";

const kept = (start) => { const m = new Map(start ? [[KEY, start]] : []); return { getItem: (k) => m.get(k) ?? null, setItem: (k, v) => m.set(k, v), m }; };
function page(getStorage, { n = 6, high = 843 } = {}) {
  const doc = Object.assign(fakeDoc(), { adoptedStyleSheets: [] });
  const css = [];
  const win = { CSSStyleSheet: class { replaceSync(t) { css.push(t); } } };
  const handle = Object.assign(doc.createElement("button"), { offsetHeight: 13 });
  handle.removeEventListener = (k) => { delete handle.listeners[k]; };
  const work = { clientHeight: high };
  const cards = Object.assign(doc.createElement("div"), { children: Array(n).fill(0), clientWidth: 1408 });
  return { css, handle, work, panel: createPanel({ doc, win, work, cards, handle, getStorage }) };
}
const press = (key) => ({ key, preventDefault() {} });

test("★ three rows at most, however many agents there are, and no card lower than 72 px", () => {
  for (let n = 1; n <= 40; n += 1) {
    for (const w of [600, 880, 1100, 1408, 1900]) {
      for (let h = 96; h <= 700; h += 13) {
        const [rows, columns] = shape(n, w, h);
        assert.ok(rows <= 3 && columns === Math.ceil(n / rows), `${n} cards in ${rows} rows of ${columns}`);
        assert.ok(rows === 1 || (h - 24 - 10 * (rows - 1)) / rows >= LOW, `${n} cards at ${h} px are too low in ${rows} rows`);
      }
    }
  }
  assert.deepEqual([shape(6, 1408, USUAL), shape(10, 1408, USUAL), shape(10, 1408, 320), shape(12, 1408, 400)], [[2, 3], [2, 5], [3, 4], [3, 4]]);
});

test("★ the handle moves with the mouse and the keyboard, is remembered, and leaves the graph its 340 px", () => {
  const s = kept();
  const p = page(() => s);
  assert.equal(p.panel.high(), USUAL);
  p.handle.listeners.pointerdown({ preventDefault() {}, pointerId: 1, clientY: 600 });
  p.handle.listeners.pointermove({ clientY: 540 });
  assert.equal(p.panel.high(), 260);
  p.handle.listeners.pointermove({ clientY: -900 });
  assert.equal(843 - 13 - p.panel.high(), GRAPH, "it takes the graph's room");
  p.handle.listeners.pointermove({ clientY: 560 });
  p.handle.listeners.pointerup();
  assert.deepEqual([p.panel.high(), s.m.get(KEY), p.css.at(-1)], [240, "240", ":root { --cards: 240px; --columns: 3; }"]);
  p.handle.listeners.keydown(press("ArrowUp"));
  p.handle.listeners.keydown(press("ArrowUp"));
  p.handle.listeners.keydown(press("ArrowDown"));
  assert.equal(p.panel.high(), 260);
  assert.equal(page(() => s).panel.high(), 260, "it's forgotten");
  p.handle.listeners.dblclick();
  assert.deepEqual([p.panel.high(), s.m.get(KEY)], [USUAL, String(USUAL)]);
});

test("a small window shrinks the panel, and a big one gives it back", () => {
  const p = page(() => kept("400"));
  assert.equal(p.panel.high(), 400);
  p.work.clientHeight = 600;
  p.panel.fit();
  assert.equal(p.panel.high(), 600 - 13 - GRAPH);
  p.work.clientHeight = 843;
  p.panel.fit();
  assert.equal(p.panel.high(), 400);
});

test("storage that throws, or holds nonsense, means the usual height", () => {
  for (const broken of [() => { throw new Error("blocked"); }, () => kept("tall")]) {
    const p = page(broken);
    assert.equal(p.panel.high(), USUAL);
    p.handle.listeners.keydown(press("ArrowUp"));
    assert.equal(p.panel.high(), USUAL + 20);
  }
});
