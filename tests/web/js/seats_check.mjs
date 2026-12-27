// The real graph, drawn on a small document, for tests/web/test_seats.py: what each agent's circle (its ring, with its arrows at full
// size) touches, and every line between two folders, measured from what's drawn. Reads {graph, cards, sizes: [[W, H]], lids} as
// JSON lines from stdin.
import { createInterface } from "node:readline";
import { createGraph } from "../../../src/daedalus/web/static/graph.js";
import { all, fakeDoc } from "./fakedom.mjs";

const REACH = 58; // from an agent's middle to an arrow's tip, at full size, as routes.js has it
const numbers = (s) => s.match(/-?\d+(\.\d+)?/g).map(Number);
function toSegment(p, a, b) {
  const l = Math.hypot(a[0] - b[0], a[1] - b[1]) ** 2 || 1;
  const t = Math.max(0, Math.min(1, ((p[0] - a[0]) * (b[0] - a[0]) + (p[1] - a[1]) * (b[1] - a[1])) / l));
  return Math.hypot(p[0] - a[0] - (b[0] - a[0]) * t, p[1] - a[1] - (b[1] - a[1]) * t);
}
const wide = (t) => Math.ceil([...t].length * 7.3) + 1; // as fakedom's canvas and graph.js measure
const num = (e, k) => Number(e.getAttribute(k));
const toBox = ([x, y], b) => Math.hypot(x - Math.max(b.x, Math.min(b.x + b.w, x)), y - Math.max(b.y, Math.min(b.y + b.h, y)));

for await (const line of createInterface({ input: process.stdin })) {
  const { graph: given, cards, sizes, lids = [] } = JSON.parse(line);
  const out = [];
  for (const [W, H] of sizes) {
    const doc = fakeDoc();
    const svg = doc.createElement("svg");
    Object.assign(svg, { clientWidth: W, clientHeight: H });
    const boxes = lids.map(({ right, bottom, w, h, x, y }) => ({ w, h, x: right === undefined ? x : W - right - w, y: bottom === undefined ? y : H - bottom - h }));
    const g = createGraph({ doc, svg, still: { matches: true }, later() {}, onAgent() {}, onPress() {}, onUnknown() {},
      feed: { of: () => ({ view: () => [] }) } });
    const cpu = () => process.cpuUsage().user / 1000;
    const start = cpu();
    g.setCovers(boxes, boxes);
    g.setGraph(given);
    g.setAgents(cards);
    const took = cpu() - start;
    for (let i = 0; i < 400; i += 1) g.frame(1 / 30); // the lines between folders are worked out over some frames
    const agents = all(svg, (e) => e.className === "ag").map((e) => {
      const [x, y, k] = e.attrs.transform.match(/-?\d+(\.\d+)?/g).map(Number);
      return { id: e.dataset.id.slice(6), at: [x, y], r: REACH * k, k };
    });
    const touches = [];
    let gap = Infinity;
    let file = Infinity; // from a circle to the nearest file
    const clear = (a, what, d) => {
      gap = Math.min(gap, d - a.r);
      if (d < a.r) touches.push(`${a.id} covers ${what} by ${(a.r - d).toFixed(0)} px`);
    };
    for (const n of all(svg, (e) => e.classList.contains("n"))) {
      const id = n.dataset.id;
      const shape = n.children[0];
      for (const a of agents) {
        if (shape.tag === "circle") file = Math.min(file, Math.hypot(num(shape, "cx") - a.at[0], num(shape, "cy") - a.at[1]) - num(shape, "r") - a.r);
        if (shape.tag === "circle") clear(a, `the file ${id}`, Math.hypot(num(shape, "cx") - a.at[0], num(shape, "cy") - a.at[1]) - num(shape, "r"));
        else clear(a, `the folder ${id}`, toBox(a.at, { x: num(shape, "x"), y: num(shape, "y"), w: num(shape, "width"), h: num(shape, "height") }));
      }
    }
    for (const n of all(svg, (e) => e.className === "nl" && e.parent.classList.contains("named"))) {
      for (const a of agents) clear(a, `the name ${n.textContent}`, toBox(a.at, { x: num(n, "x"), y: num(n, "y") - 13, w: wide(n.textContent), h: 17 }));
    }
    for (const b of boxes) for (const a of agents) clear(a, "what's over the graph", toBox(a.at, b));
    let apart = Infinity;
    agents.forEach((a, i) => agents.slice(i + 1).forEach((b) => {
      const d = Math.hypot(a.at[0] - b.at[0], a.at[1] - b.at[1]) - a.r - b.r;
      apart = Math.min(apart, d);
      if (d < 0) touches.push(`${a.id} and ${b.id} overlap by ${(-d).toFixed(0)} px`);
    }));
    const off = agents.filter((a) => a.at.some((v, d) => v - a.r < 0 || v + a.r > [W, H][d])).map((a) => a.id);
    const roads = all(svg, (e) => e.classList.contains("road")).map((e) => ({ key: e.getAttribute("data-road"), L: numbers(e.attrs.d) }));
    const through = [];
    for (const { key, L } of roads) {
      const at = L.reduce((ps, v, i) => (i % 2 ? [...ps.slice(0, -1), [ps[ps.length - 1][0], v]] : [...ps, [v]]), []);
      for (const a of agents) {
        const near = Math.min(...at.slice(1).map((p, i) => toSegment(a.at, at[i], p)));
        if (near < a.r) through.push(`${key} passes ${near.toFixed(0)} px from ${a.id}, which reaches ${a.r.toFixed(0)}`);
      }
    }
    const small = agents.find((a) => a.id !== "orchestrator");
    const big = agents.find((a) => a.id === "orchestrator");
    out.push({ size: [W, H], touches, gap, file, apart, off, took, through, roads: roads.length, scale: small?.k, big: big?.k,
      agents: Object.fromEntries(agents.map((a) => [a.id, a.at])),
      folders: Object.fromEntries([...g.seated().folders].map(([id, f]) => [id, [f.x, f.y]])) });
  }
  process.stdout.write(`${JSON.stringify(out)}\n`);
}
