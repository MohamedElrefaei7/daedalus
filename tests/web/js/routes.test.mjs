// Lines go round the agents (commit 22f): each piece by itself. The whole page's lines are measured in lines_check.mjs.
import assert from "node:assert/strict";
import { test } from "node:test";
import { BIG, REACH, arc, bend, best, circle, createRouter, dist, shape } from "../../../src/daedalus/web/static/routes.js";
import { createGraph } from "../../../src/daedalus/web/static/graph.js";
import { createSlots } from "../../../src/daedalus/web/static/slots.js";
import { all, fakeDoc } from "./fakedom.mjs";

const SIZE = [1000, 600];
const end = (steps) => { for (;;) { const s = steps.next(); if (s.done) return s.value; } };
const near = (L, at) => Math.min(...L.map((p) => dist(p, at)));

test("★ with nothing in the way a line is one plain curve that leaves along its arrow", () => {
  const s = { p: [100, 300], u: [0.8, -0.6] };
  const e = { p: [700, 300], u: null };
  const L = end(shape(s, e, best(s.p, e.p, [], [], SIZE), [], []));
  const plain = arc(s, e);
  assert.ok(L.slice(0, 30).every((p) => near(plain, p) < 12), "it isn't the plain curve");
  assert.ok(dist(L[L.length - 1], e.p) < 12, "it doesn't reach its file");
});

test("★ with an agent in the way it takes the shorter side, and a line that would be crossed counts as longer", () => {
  const O = [{ c: [400, 310], r: 60 }];
  const [S, E] = [[100, 300], [700, 300]];
  const above = best(S, E, O, [], SIZE);
  assert.ok(above.some((p) => p[1] < 260) && near(above, O[0].c) >= 59, "it doesn't go round the near side");
  const other = [[400, 0], [400, 262]];
  const line = Array.from({ length: 33 }, (_, i) => [other[0][0], (other[1][1] * i) / 32]);
  assert.ok(best(S, E, O, [line], SIZE).some((p) => p[1] > 360), "it crosses a line it could have gone round");
});

test("★ a file inside an agent's circle can still be reached", () => {
  const O = [circle([500, 300], BIG)]; // the biggest there is
  for (const at of [[455, 300], [500, 262], [530, 330], [545, 290], [500, 330]]) {
    const s = { p: [100, 300], u: [1, 0] };
    const L = end(shape(s, { p: at, u: null }, best(s.p, at, O, [], SIZE), O, []));
    const steps = L.slice(1).map((p, i) => dist(p, L[i]));
    assert.ok(dist(L[L.length - 1], at) < 13, "the line stops outside the circle");
    assert.ok(bend(L) < 30, `the circle keeps the line out: it jumps in at ${bend(L).toFixed(0)}°`);
    assert.ok(Math.max(...steps) < 2 * Math.min(...steps), "the circle keeps the line out: it jumps in at the end");
    assert.ok(steps.reduce((a, b) => a + b) < 1.06 * dist(s.p, at), "the circle keeps the line out: it goes round first");
  }
});

test("★ a line that has to change shape eases from the old curve to the new one, over about half a second", () => {
  const router = createRouter(() => 0);
  router.setWorld(SIZE, new Map([["a", { c: [100, 300], r: 60 }]]));
  router.setLines(new Map([["a>1", { a: "a", end: [700, 300] }]]));
  router.work();
  router.rest("a>1", { p: [160, 300], u: [1, 0] }, { p: [700, 300], u: null });
  router.work();
  const first = router.line("a>1", 0.016);
  router.rest("a>1", { p: [142, 342], u: [0.7, 0.7] }, { p: [700, 300], u: null });
  router.work();
  const step = router.line("a>1", 0.016);
  assert.ok(dist(step[8], first[8]) < 1, "it jumped");
  let t = 0.016;
  while (!router.settled("a>1")) { router.line("a>1", 0.016); t += 0.016; }
  assert.ok(t > 0.4 && t < 0.7, `it took ${t.toFixed(2)} s`);
  assert.ok(dist(router.line("a>1")[8], first[8]) > 5);
});

function page(ask = "tests") {
  const doc = fakeDoc();
  const svg = doc.createElement("svg");
  Object.assign(svg, { clientWidth: 1440, clientHeight: 640 });
  const agents = { orchestrator: {}, backend: {}, tests: {}, docs: {}, ...(ask !== "tests" ? { web: {} } : {}) };
  const slots = new Map(Object.keys(agents).map((a) => [a, createSlots(() => 0)]));
  const graph = createGraph({ doc, svg, still: { matches: false }, later() {}, onAgent() {}, onPress() {}, onUnknown() {}, feed: { of: (a) => slots.get(a) } });
  graph.setGraph({ project: "p", agents, links: [], folders: [{ id: "src/", name: "src", collapsed: false, files: [1, 2, 3].map((n) => ({ id: `src/${n}.py`, name: `${n}.py` })) }] });
  graph.setAgents(Object.keys(agents).map((slug) => ({ slug, name: slug, asking: false, from: { files: [] }, doing: "" })));
  slots.get("backend").start({ span: "1", kind: "ask", target_kind: "agent", target: ask });
  slots.get("backend").start({ span: "2", kind: "read", target_kind: "file", target: "src/1.py" });
  slots.get("docs").start({ span: "3", kind: "read", target_kind: "file", target: "src/2.py" });
  graph.draw();
  const run = (s) => { for (let t = 0; t < s; t += 1 / 60) graph.frame(1 / 60); };
  run(2);
  const agent = (slug) => all(svg, (e) => e.dataset?.id === `agent:${slug}` || e.dataset?.id?.slice(6) === slug)[0];
  return { svg, graph, run, agent, off: () => Object.keys(agents).filter((a) => agent(a).classList.contains("off")), lines: () => all(svg, (e) => e.className.startsWith("beam ")).map((e) => Number(e.attrs.opacity)) };
}

test("★ hovering an agent quiets the rest, but never who it's talking to", () => {
  const { svg, run, agent, off, lines } = page();
  assert.deepEqual(off(), []);
  assert.deepEqual(lines(), [1, 1, 1]);
  agent("backend").listeners.pointerenter({});
  assert.ok(!off().includes("tests"), "it fades the agent the hovered one is talking to");
  assert.deepEqual(off(), ["orchestrator", "docs"]);
  assert.ok(svg.classList.contains("solo"));
  const mine = all(svg, (e) => e.classList?.contains("mine"));
  assert.ok(mine.length > 0 && mine.every((n) => n.classList.contains("on")), "its own files aren't kept bright");
  run(1 / 30);
  const part = Math.min(...lines());
  assert.ok(part > 0.5 && part < 1, "the lines don't fade, they jump");
  run(0.5);
  assert.deepEqual(lines().sort(), [0.1, 1, 1], "only the other agent's line steps back");
  agent("backend").listeners.pointerleave({});
  run(0.5);
  assert.deepEqual([off(), lines().every((o) => o > 0.98)], [[], true]);
});

test("★ pointing at an agent's card does on the graph what pointing at the agent does", () => {
  const { svg, graph, run, off } = page();
  const tag = () => all(svg, (e) => e.className.startsWith("callout"))[0]?.textContent || "";
  graph.call("backend", true);
  assert.ok(tag().toLowerCase().includes("backend"), "no nametag");
  assert.deepEqual(off(), ["orchestrator", "docs"]);
  graph.call("tests", false); // another card's
  assert.ok(tag());
  graph.call("nobody", true);
  graph.call("backend", false);
  run(0.1);
  assert.deepEqual([tag(), off()], ["", []]);
});

test("★ an arrow points the way its line sets off, not straight at the target", () => {
  const { agent, graph } = page("docs"); // the orchestrator is in between
  const at = graph.seated().agents;
  const [from, to, o] = ["backend", "docs", "orchestrator"].map((a) => at.get(a));
  const off = Math.abs((to[0] - from[0]) * (o[1] - from[1]) - (to[1] - from[1]) * (o[0] - from[0])) / dist(from, to);
  assert.ok(off < REACH * BIG, "the orchestrator has to be in between for this to say anything");
  const turns = agent("backend").children.filter((e) => e.tag === "polygon" && /act-ask/.test(e.className)).map((e) => Number(e.attrs.transform.match(/rotate\((-?[\d.]+)/)[1]));
  const angle = (x, y) => Math.atan2(y - from[1], x - from[0]) * 180 / Math.PI;
  const [x, y] = graph.beam("backend~docs").slice(1).split("Q")[0].split(" ").map(Number);
  assert.ok(Math.abs(((turns[0] - angle(...to) + 540) % 360) - 180) > 8, "it points straight at an agent its line goes round");
  assert.ok(Math.abs(angle(x, y) - turns[0]) < 1, "its line starts somewhere else");
});
