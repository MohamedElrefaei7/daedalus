// The tree as it's really drawn (commit 25b), for tests/web/test_version_tree.py: each history as a JSON line from stdin, at each width.
// ★ It reads the drawn lines and names, not the layout's own numbers: whether two names overlap, and whether a line crosses a name.
import { createInterface } from "node:readline";
import { createTree } from "../../../src/daedalus/web/static/tree.js";
import { all, fakeDoc, find } from "./fakedom.mjs";

const WORDS = { earlier: "Earlier", project: "Your project", now: "Now", tree: "Tree", keys: "Keys", list: "List", fewer: "Show less", from: "left after", back: "came in at" };
const wide = (t) => Math.ceil([...t].length * 7.3) + 1; // as fakedom's canvas measures
const num = (e, k) => Number(e.getAttribute(k));
const nums = (s) => s.match(/-?\d+(\.\d+)?/g).map(Number);

function samples(d) {
  const out = [];
  let at = null;
  for (const [, op, rest] of d.matchAll(/([MLC])([^MLC]*)/g)) {
    const v = nums(rest);
    if (op === "L") for (let i = 0; i <= 200; i += 1) out.push([at[0] + ((v[0] - at[0]) * i) / 200, at[1] + ((v[1] - at[1]) * i) / 200]);
    if (op === "C") for (let i = 0; i <= 60; i += 1) {
      const t = i / 60, u = 1 - t, b = (k) => u ** 3 * at[k] + 3 * u * u * t * v[k] + 3 * u * t * t * v[2 + k] + t ** 3 * v[4 + k];
      out.push([b(0), b(1)]);
    }
    at = v.slice(-2);
  }
  return out;
}
const hit = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
const inside = ([x, y], b, r = 0) => x > b.x - r && x < b.x + b.w + r && y > b.y - r && y < b.y + b.h + r;

const wrong = [], widest = {};
let names = 0, drawings = 0;
for await (const text of createInterface({ input: process.stdin })) {
  const { name, tree } = JSON.parse(text);
  for (const W of [1040, 624, 400]) for (const open of [false, true]) {
    const doc = fakeDoc(), box = doc.createElement("div"), list = doc.createElement("details");
    box.clientWidth = W;
    const t = createTree({ doc, box, list, onPick() {} });
    t.update(tree, WORDS);
    if (open) {
      const first = find(box, (e) => e.getAttribute("aria-label") === "Earlier");
      if (!first) continue;
      first.listeners.click({ isTrusted: true });
    }
    const svg = box.children[0], say = (w) => wrong.push(`${name}, ${W} px${open ? ", all of it" : ""}: ${w}`);
    const texts = all(svg, (e) => e.tag === "text").map((e) => {
      const w = wide(e.textContent), x = num(e, "x") - (e.getAttribute("text-anchor") === "end" ? w : 0);
      return { t: e.textContent, g: e.parent, x, y: num(e, "y") - 13, w, h: 17 };
    });
    const [vw, vh] = [num(svg, "width"), num(svg, "height")];
    texts.forEach((a, i) => {
      names += 1;
      if (a.x < 0 || a.y < 0 || a.x + a.w > vw || a.y + a.h > vh) say(`“${a.t}” leaves the picture`);
      for (const b of texts.slice(i + 1)) if (hit(a, b)) say(`“${a.t}” and “${b.t}” overlap`);
    });
    for (const p of all(svg, (e) => e.tag === "path" && !e.className.includes("v-hit"))) {
      const pts = samples(p.getAttribute("d"));
      for (const a of texts) if (pts.some((q) => inside(q, a))) say(`the line of “${p.parent.getAttribute("aria-label") || "the project"}” crosses “${a.t}”`);
    }
    for (const c of all(svg, (e) => e.tag === "circle" && !e.className.includes("v-near"))) {
      for (const a of texts) if (inside([num(c, "cx"), num(c, "cy")], a, num(c, "r") - 1)) say(`a point sits on “${a.t}”`);
    }
    if (!open) { // ★ nothing is left out: every line and point is there, or is behind "Earlier"
      const labels = all(svg, (e) => e.getAttribute("role") === "button").length, rows = all(list, (e) => e.tag === "li").length;
      if (rows !== tree.works.length + tree.points.length) say("the list leaves something out");
      if (!find(svg, (e) => e.getAttribute("aria-label") === "Earlier") && labels !== rows) say("something isn't drawn");
      for (const w of tree.works) if (w.to === null && !texts.some((a) => a.g.getAttribute("aria-label") === `${w.title}: ${w.said}`)) say(`${w.title} isn't finished, and isn't there`);
    } else if (all(svg, (e) => e.getAttribute("role") === "button").length !== tree.works.length + tree.points.length) say("Earlier doesn't open all of it");
    widest[name] = Math.max(widest[name] || 0, vw);
    drawings += 1;
  }
}
process.stdout.write(JSON.stringify({ wrong: [...new Set(wrong)].slice(0, 12), count: wrong.length, names, drawings, widest }));
