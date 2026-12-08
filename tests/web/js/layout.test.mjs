// Sidebars that hide and resize (commit 16d): limits, the narrow-window rule, and a layout that still renders when
// localStorage throws. Run by tests/web/test_js.py with `node --test`, only when Node is installed.
import { test } from "node:test";
import assert from "node:assert/strict";

import { clampWidth, cssFor, DEFAULTS, dragWidth, initLayout, loadLayout, saveLayout, shortcut, toggleSide }
  from "../../../src/daedalus/web/static/layout.js";

function fakePage(width, storage) {
  const els = {};
  const el = (id) => (els[id] ||= {
    id, classes: new Set(), attrs: {}, listeners: {}, title: "",
    classList: { toggle(c, on) { if (on) els[id].classes.add(c); else els[id].classes.delete(c); } },
    setAttribute(k, v) { this.attrs[k] = v; },
    addEventListener(n, fn) { this.listeners[n] = fn; },
  });
  const sheets = [];
  class CSSStyleSheet { constructor() { this.text = ""; sheets.push(this); } replaceSync(t) { this.text = t; } }
  const doc = { adoptedStyleSheets: [], getElementById: el, listeners: {}, addEventListener(n, fn) { this.listeners[n] = fn; } };
  const win = { innerWidth: width, CSSStyleSheet, listeners: {}, addEventListener(n, fn) { this.listeners[n] = fn; } };
  Object.defineProperty(win, "localStorage", { get: storage });
  return { doc, win, els, sheets };
}

const throws = () => { throw new Error("SecurityError: storage is disabled"); };

test("when localStorage throws, the layout still renders with the defaults", () => {
  const page = fakePage(1400, throws);
  const lay = initLayout({ doc: page.doc, win: page.win });
  assert.equal(page.sheets[0].text, ":root { --sidebar-width: 220px; --panel-width: 440px; }");
  assert.deepEqual(lay.get(), DEFAULTS);
  assert.equal(page.els.app.classes.size, 0);
  lay.toggle("left"); // saving throws too: still no error, and the page follows
  assert.ok(page.els.app.classes.has("left-closed"));
  assert.equal(saveLayout(throws, DEFAULTS), false);
  assert.deepEqual(loadLayout(() => ({ getItem: () => "{not json" })), DEFAULTS);
});

test("a sidebar can't be dragged past 200 px or half the window", () => {
  assert.equal(dragWidth("left", 40, 1400), 200);
  assert.equal(dragWidth("left", 1100, 1400), 700);
  assert.equal(dragWidth("right", 1350, 1400), 200);
  assert.equal(dragWidth("right", 100, 1400), 700);
  assert.equal(dragWidth("left", 330, 1400), 330);
  assert.equal(clampWidth(5000, 1000), 500);
  assert.equal(clampWidth(Number.NaN, 1000), 200);
  assert.equal(cssFor({ left: 9000, right: 10 }, 1200), ":root { --sidebar-width: 600px; --panel-width: 200px; }");
});

test("remembered, toggled, and below 900 px opening one closes the other", () => {
  const store = new Map();
  const storage = { getItem: (k) => store.get(k) ?? null, setItem: (k, v) => store.set(k, v) };
  saveLayout(() => storage, { left: 300, right: 500, leftOpen: false, rightOpen: true });
  assert.deepEqual(loadLayout(() => storage), { left: 300, right: 500, leftOpen: false, rightOpen: true });
  const wide = toggleSide({ ...DEFAULTS, rightOpen: false }, "right", 1400);
  assert.deepEqual([wide.leftOpen, wide.rightOpen], [true, true]);
  const narrow = toggleSide({ ...DEFAULTS, rightOpen: false }, "right", 800);
  assert.deepEqual([narrow.leftOpen, narrow.rightOpen], [false, true]);
  const page = fakePage(800, () => storage);
  initLayout({ doc: page.doc, win: page.win }); // a narrow window with both remembered open: the panels give way
  assert.equal(shortcut({ metaKey: true, key: "\\" }), "left");
  assert.equal(shortcut({ ctrlKey: true, key: "." }), "right");
  assert.equal(shortcut({ key: "." }), null);
});
