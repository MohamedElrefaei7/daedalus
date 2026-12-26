// Five minutes of ten agents at work on the real graph (commit 22f), for tests/web/test_lines.py. The schedule is made from a
// fixed seed and the clock is this file's. Every half second it measures each settled line as it's drawn. Reads one graph as
// JSON from stdin, with the stage's size; writes what it measured, as JSON. `timed`: routing is given this thread's own clock, so
// a busy machine doesn't count; otherwise one that counts steps, so every run is the same.
import { readFileSync } from "node:fs";
import { REACH, createRouter } from "../../../src/daedalus/web/static/routes.js";
import { createGraph } from "../../../src/daedalus/web/static/graph.js";
import { createSlots } from "../../../src/daedalus/web/static/slots.js";
import { all, fakeDoc } from "./fakedom.mjs";

const { graph: given, size: [W, H], minutes, timed } = JSON.parse(readFileSync(0, "utf8"));
const cpu = () => (process.threadCpuUsage ? (({ user, system }) => (user + system) / 1000)(process.threadCpuUsage()) : performance.now());
const FRAME = 1 / 30;
const dist = (p, q) => Math.hypot(p[0] - q[0], p[1] - q[1]);
const side = (a, b, c) => (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]);
const cuts = (a, b, c, d) => side(a, b, c) * side(a, b, d) < 0 && side(c, d, a) * side(c, d, b) < 0;
const angle = (a, b) => (Math.atan2(b[1] - a[1], b[0] - a[0]) * 180) / Math.PI;
const between = (a, b) => Math.abs(((((b - a) % 360) + 540) % 360) - 180);
const numbers = (s) => s.match(/-?\d+(\.\d+)?/g).map(Number);
function toSegment(p, a, b) {
  const l = dist(a, b) ** 2 || 1;
  const t = Math.max(0, Math.min(1, ((p[0] - a[0]) * (b[0] - a[0]) + (p[1] - a[1]) * (b[1] - a[1])) / l));
  return dist(p, [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]);
}
// The points a drawn line was given (routes.js's path: M p0, then Q p mid …, L pn).
function points(d) {
  const v = numbers(d);
  const L = [[v[0], v[1]]];
  for (let i = 2; i + 3 < v.length; i += 4) L.push([v[i], v[i + 1]]);
  return [...L, v.slice(-2)];
}

{
  let x = 22;
  const rnd = () => { x = (x * 1664525 + 1013904223) % 4294967296; return x / 4294967296; };
  const pick = (list) => list[Math.floor(rnd() * list.length)];
  const doc = fakeDoc();
  const svg = doc.createElement("svg");
  Object.assign(svg, { clientWidth: W, clientHeight: H });
  let t = 0;
  const files = given.folders.flatMap((f) => (f.collapsed ? [] : f.files.map((y) => y.id)));
  const team = Object.keys(given.agents);
  const slots = new Map(team.map((a) => [a, createSlots(() => t * 1000)]));
  const router = createRouter(timed ? cpu : (() => { let steps = 0; return () => (steps += 0.4); })());
  const graph = createGraph({ doc, svg, router, still: { matches: false }, later() {}, onAgent() {}, onPress() {}, onUnknown() {}, feed: { of: (a) => slots.get(a) } });
  graph.setGraph(given);
  graph.setAgents(Object.entries(given.agents).map(([slug, at]) => ({ slug, name: slug, at, asking: false, from: { files: [] }, doing: "" })));
  const open = new Map(team.map((a) => [a, []])); // what each does, and until when
  let n = 0;
  const out = { lines: 0, samples: 0, through: 0, own: 0, crossings: 0, kink: 0, off: 0, flips: 0, slowest: 0, unreached: 0, outside: 0, wires: 0, examples: [] };
  const say = (what) => { if (out.examples.length < 5) out.examples.push(`${W} px, ${t.toFixed(1)} s: ${what}`); };
  const passed = new Map(); // line -> the side it passes each agent on
  const born = new Set(); // every line there was
  let ratio = 0;
  let next = 0.5;
  for (; t < minutes * 60; t += FRAME) {
    let changed = false;
    for (const a of team) {
      const mine = open.get(a);
      for (const o of mine.filter((o) => o.until <= t)) { slots.get(a).end(o.span); mine.splice(mine.indexOf(o), 1); changed = true; }
      if (!mine.length && rnd() < FRAME * 1.2) { // about as often as a real agent starts something
        const span = () => `s${(n += 1)}`;
        const what = rnd();
        const add = (kind, target_kind, target, s) => { const id = span(); slots.get(a).start({ span: id, kind, target_kind, target }); mine.push({ span: id, until: t + s }); };
        if (what < 0.25) add("ask", "agent", pick(team.filter((b) => b !== a)), 3 + rnd() * 3);
        else for (let k = what < 0.6 ? 1 : 2 + Math.floor(rnd() * 3); k > 0; k -= 1) add(what < 0.5 ? "write" : "read", "file", pick(files), 2 + rnd() * 4);
        changed = true;
      }
      changed = slots.get(a).settle() || changed;
    }
    if (changed) graph.draw();
    graph.frame(FRAME);
    out.slowest = Math.max(out.slowest, router.spent);
    if (t < next) continue;
    next += 0.5;
    out.samples += 1;

    const agents = new Map(all(svg, (e) => e.className.split(" ")[0] === "ag").map((g) => {
      const [ax, ay, k] = numbers(g.attrs.transform);
      const arrows = g.children.filter((e) => e.tag === "polygon").map((e) => {
        const [ang, hub, , size] = numbers(e.attrs.transform.replace("scale(", "scale(0 "));
        const u = [Math.cos((ang * Math.PI) / 180), Math.sin((ang * Math.PI) / 180)];
        const corner = ([px, py]) => { const X = hub + (px - hub) * size; const Y = py * size; return [ax + (X * u[0] - Y * u[1]) * k, ay + (X * u[1] + Y * u[0]) * k]; };
        return { ang, busy: /act-/.test(e.className), corners: [[55.4, 0], [18.3, -21.2], [48.7, 0], [18.3, 21.2]].map(corner) };
      });
      return [g.dataset.id.slice(6), { at: [ax, ay], k, arrows }];
    }));
    for (const id of [...passed.keys()]) if (!graph.wires().has(id.split("|")[0])) passed.delete(id); // that line is over
    const lines = [];
    for (const [key, w] of graph.wires()) {
      if (!router.settled(key) || !graph.atRest(key)) continue;
      lines.push({ key, a: w.a, b: w.b, L: points(graph.beam(key)), end: w.act?.end });
    }
    out.lines += lines.length;
    out.wires += graph.wires().size;
    for (const { key, a, b, L, end } of lines) {
      born.add(key);
      const straight = dist(L[0], L[L.length - 1]);
      ratio += L.slice(1).reduce((s, p, i) => s + dist(p, L[i]), 0) / (straight || 1);
      for (const [slug, o] of agents) {
        const near = Math.min(...L.slice(1).map((p, i) => toSegment(o.at, L[i], p)));
        const sweep = Math.min(55.4 * o.k, end ? dist(end, o.at) - 16 : Infinity); // a file inside it may be reached
        if (slug !== a && slug !== b) {
          if (near < sweep) { out.through += 1; say(`${key} passes ${near.toFixed(0)} px from ${slug}, which reaches ${sweep.toFixed(0)}`); }
          const [S, E] = [agents.get(a).at, b ? agents.get(b).at : end]; // which side of it, where it's between the two ends
          const off = side(S, E, o.at) / dist(S, E);
          const along = ((o.at[0] - S[0]) * (E[0] - S[0]) + (o.at[1] - S[1]) * (E[1] - S[1])) / dist(S, E) ** 2;
          if (Math.abs(off) < REACH * o.k && along > 0.05 && along < 0.95 && !(end && dist(end, o.at) < REACH * o.k + 9)) { // one that ends there doesn't pass it
            const close = L.reduce((m, p) => (dist(p, o.at) < dist(m, o.at) ? p : m));
            const now = Math.sign(side(S, E, close) / dist(S, E) - off);
            const id = `${key}|${slug}`;
            if (passed.has(id) && passed.get(id) !== now) out.flips += 1;
            passed.set(id, now);
          }
        } else if (L.slice(1).some((p, i) => toSegment(o.at, L[i], p) < 19.3 * o.k || o.arrows.some((r) => r.corners.some((c, j) => cuts(L[i], p, c, r.corners[(j + 1) % 4]))))) out.own += 1;
      }
      for (let i = 1; i < L.length - 1; i += 1) out.kink = Math.max(out.kink, between(angle(L[i - 1], L[i]), angle(L[i], L[i + 1])));
      for (const [slug, from] of [[a, L], [b, [...L].reverse()]]) {
        if (!slug) continue;
        const o = agents.get(slug);
        const arrow = o.arrows.filter((r) => r.busy).sort((p, q) => dist(p.corners[0], from[0]) - dist(q.corners[0], from[0]))[0];
        if (arrow) out.off = Math.max(out.off, between(arrow.ang, angle(from[0], from[1])));
      }
      if (L.some(([px, py], i) => i > 0 && i < L.length - 1 && (px < 0 || py < 0 || px > W || py > H))) { out.outside += 1; say(`${key} leaves the stage`); }
      if (end && Math.min(toSegment(end, agents.get(a).at, L[0]), ...L.map((p) => dist(p, end))) > 14.5) out.unreached += 1; // its arrow may be on it
    }
    for (let i = 0; i < lines.length; i += 1) {
      for (let j = i + 1; j < lines.length; j += 1) {
        const [A, B] = [lines[i].L, lines[j].L];
        if (A.slice(1).some((p, k) => B.slice(1).some((q, m) => cuts(A[k], p, B[m], q)))) out.crossings += 1;
      }
    }
  }
  for (let i = 0; i < 90; i += 1) graph.frame(FRAME); // whatever was still to do
  const before = router.worked;
  for (let i = 0; i < 90; i += 1) { graph.draw(); graph.frame(FRAME); } // three seconds in which nothing changes
  Object.assign(out, { longer: ratio / out.lines, worked: router.worked, idle: router.worked - before, left: router.waiting() });
  out.born = born.size;
  out.links = given.links.length;
  process.stdout.write(JSON.stringify(out));
}
