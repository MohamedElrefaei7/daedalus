// The workspace's graph (commit 17b): folders and files round the edge, agents in the middle, each with two arrows.
// ★ Every position comes from the server's layout module; this file only scales it to the stage and draws. Text is
// always set with textContent. Moving parts are placed by one constructed stylesheet (the CSP allows no inline style).
import { indexGraph, resolve } from "./targets.js";
import { turn } from "./turn.js";

const NS = "http://www.w3.org/2000/svg";
const LIT_MS = 700; // how long a skipped file stays lit
const EDGE = 16;
// The symbol, traced from the prototype's drawing: arrow 0 points at -45 degrees, arrow 1 opposite.
const K = 0.075;
const points = (p) => p.map((v) => v.map((n) => (n * K).toFixed(1)).join()).join(" ");
const ARROWS = [[[522, -522], [-27, -372], [459, -459], [372, 29]], [[-522, 522], [27, 372], [-459, 459], [-372, -29]]].map(points);
const COLOUR = { write: "write", ask: "ask", answer: "ask" }; // everything else is a kind of reading

export function symbol(doc, parent, id) {
  const el = (tag, attrs) => {
    const e = doc.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
    parent.append(e);
    return e;
  };
  el("circle", { class: "ring", r: 18 });
  return ARROWS.map((p, i) => el("polygon", { class: "arr", points: p, ...(id ? { id: `arrow-${id}-${i}` } : {}) }));
}

export function createGraph({ doc, svg, sheet, feed, onAgent, onNote, onUnknown, later }) {
  const layers = {};
  let ix = null;
  let agents = []; // the server's cards
  let W = 0;
  let H = 0;
  const nodes = new Map(); // file or folder id -> {g, shape, label, x, y}
  const symbols = new Map(); // agent -> {g, arrows, rot}
  const rot = new Map(); // kept over a redraw, so an arrow turns on from where it was
  const lit = new Map(); // skipped files -> until when
  let active = new Set(); // what is lit or coloured now, to put out next time
  let called = null; // the agent whose label shows

  const el = (tag, attrs, parent) => {
    const e = doc.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs || {})) e.setAttribute(k, v);
    if (parent) parent.append(e);
    return e;
  };
  const small = () => W < 640;
  const inside = (v, max) => Math.min(max - EDGE, Math.max(EDGE, v));

  function place(id) {
    const file = ix.files.get(id);
    const f = ix.folders.get(file ? file.folder : id);
    const k = small() ? 0.65 : 1;
    const [dx, dy] = file ? file.off : [0, 0];
    return [inside(f.at[0] * W + dx * k, W), inside(f.at[1] * H + dy * k, H)];
  }

  function label(n) {
    if (n.label) return n.label;
    const anchor = n.x > W * 0.85 ? "end" : n.x < W * 0.15 ? "start" : "middle";
    n.label = el("text", { class: "nl", x: n.x, y: n.y + (n.file ? 22 : -11), "text-anchor": anchor }, n.g); // a folder's above, a file's below
    n.label.textContent = n.name;
    return n.label;
  }

  function node(id) {
    if (nodes.has(id)) return nodes.get(id);
    const file = ix.files.get(id);
    const folder = file ? null : ix.folders.get(id);
    const [x, y] = place(id);
    const g = el("g", { class: `n${folder ? " fold" : ""}${folder && folder.collapsed ? " many" : ""}` }, layers.nodes);
    const half = folder && folder.collapsed ? 13 : 6;
    const shape = folder
      ? el("rect", { class: "nd", x: x - half, y: y - half, width: half * 2, height: half * 2, rx: 3 }, g)
      : el("circle", { class: "nd", cx: x, cy: y, r: 4 }, g);
    const n = { g, shape, x, y, name: (file || folder).name, label: null, file: !!file };
    if (folder) {
      label(n);
      n.label.setAttribute("y", y - half - 5);
    } else {
      el("circle", { class: "grab", cx: x, cy: y, r: 9 }, g);
      g.addEventListener("pointerenter", () => { label(n); if (layers.nodes.lastChild !== g) layers.nodes.append(g); });
      if (file.note) {
        g.classList.add("note");
        g.addEventListener("click", () => onNote(id)); // a code file does nothing yet
      }
    }
    nodes.set(id, n);
    return n;
  }

  function redraw() {
    if (!ix) return;
    W = svg.clientWidth;
    H = svg.clientHeight;
    if (!W || !H) return;
    svg.replaceChildren();
    svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
    nodes.clear();
    symbols.clear();
    active = new Set();
    for (const name of ["links", "beams", "nodes", "agents", "call"]) layers[name] = el("g", { class: name }, svg);
    const line = (a, b) => el("line", { class: "lk", x1: a[0], y1: a[1], x2: b[0], y2: b[1] }, layers.links);
    for (const f of ix.graph.folders) {
      node(f.id);
      if (f.collapsed) continue; // ★ one shape with a count: only its active files appear
      for (const file of f.files) {
        const n = node(file.id);
        line(place(f.id), [n.x, n.y]);
      }
    }
    for (const [a, b] of ix.graph.links) line(place(a), place(b));
    drawAgents();
    draw();
  }

  function drawAgents() {
    if (!layers.agents) return;
    layers.agents.replaceChildren();
    symbols.clear();
    for (const a of agents) {
      const at = ix.graph.agents[a.slug];
      if (!at) continue;
      const [x, y] = [at[0] * W, at[1] * H];
      const g = el("g", { class: "ag", transform: `translate(${x} ${y}) scale(${small() ? 0.62 : 1})`, tabindex: 0, role: "button", "aria-label": `${a.name}: open its window` }, layers.agents);
      el("circle", { class: "hit", r: 56 }, g);
      const arrows = symbol(doc, g, a.slug);
      if (!rot.has(a.slug)) rot.set(a.slug, [0, 0]);
      symbols.set(a.slug, { arrows, x, y });
      const show = () => { called = a.slug; callout(); };
      const hide = () => { called = null; callout(); };
      g.addEventListener("pointerenter", show);
      g.addEventListener("focus", show);
      g.addEventListener("pointerleave", hide);
      g.addEventListener("blur", hide);
      g.addEventListener("click", () => onAgent(a.slug));
      g.addEventListener("keydown", (e) => {
        if (e.key !== "Enter" && e.key !== " ") return;
        e.preventDefault();
        onAgent(a.slug);
      });
    }
  }

  function mark(id, cls, now) {
    const n = node(id);
    n.g.classList.add(...cls);
    if (n.file) n.shape.setAttribute("r", 8);
    label(n);
    layers.nodes.append(n.g); // on top
    now.add(id);
  }

  function draw() {
    if (!ix || !layers.beams) return;
    layers.beams.replaceChildren();
    for (const id of active) {
      const n = nodes.get(id);
      if (!n) continue;
      n.g.classList.remove("on", "lit", "act-read", "act-write", "act-ask");
      const f = ix.files.get(id);
      if (n.file) n.shape.setAttribute("r", 4);
      if (f && ix.folders.get(f.folder).collapsed) { // it only appears while it's active
        n.g.remove();
        nodes.delete(id);
      }
    }
    const now = new Set();
    const rules = [];
    const time = Date.now();
    for (const [id, until] of lit) {
      if (until <= time) lit.delete(id);
      else mark(id, ["lit"], now);
    }
    const k = small() ? 0.62 : 1;
    for (const [slug, s] of symbols) {
      const acts = [];
      for (const act of feed.of(slug).view()) {
        const to = resolve(ix, act);
        if (to && to.unknown) onUnknown(act.target);
        if (!to || (to.agent && !symbols.has(to.agent))) continue;
        const end = to.you ? [ix.graph.you[0] * W, ix.graph.you[1] * H] : to.agent ? [symbols.get(to.agent).x, symbols.get(to.agent).y] : place(to.file || to.folder);
        acts.push({ to, end, colour: COLOUR[act.kind] || "read", angle: (Math.atan2(end[1] - s.y, end[0] - s.x) * 180) / Math.PI });
      }
      const t = turn(rot.get(slug), acts.map((a) => a.angle));
      rot.set(slug, t.rot);
      for (const p of s.arrows) p.classList.remove("act-read", "act-write", "act-ask");
      acts.forEach((a, n) => {
        const i = t.arrow[n];
        s.arrows[i].classList.add(`act-${a.colour}`);
        const d = Math.hypot(a.end[0] - s.x, a.end[1] - s.y) || 1;
        const u = [(a.end[0] - s.x) / d, (a.end[1] - s.y) / d];
        const ask = a.colour === "ask";
        const from = (62 + t.push[i] * 1.4) * k;
        const stop = a.to.agent ? 62 * k : 11;
        const bend = ask ? 16 : 0;
        const A = [s.x + u[0] * from, s.y + u[1] * from];
        const Z = [a.end[0] - u[0] * stop, a.end[1] - u[1] * stop];
        const mid = [(A[0] + Z[0]) / 2 - u[1] * bend, (A[1] + Z[1]) / 2 + u[0] * bend];
        // Reading flows toward the agent, writing toward the file.
        el("path", { class: `beam act-${a.colour}${a.colour === "read" ? " in" : ""}`, d: `M${A}Q${mid} ${Z}` }, layers.beams);
        if (a.to.file) mark(a.to.file, ["on", `act-${a.colour}`], now);
        if (a.to.folder) mark(a.to.folder, ["on", `act-${a.colour}`], now);
      });
      t.rot.forEach((r, i) => {
        const out = i ? -t.push[i] : t.push[i];
        rules.push(`#arrow-${slug}-${i} { transform: rotate(${r}deg) translate(${out}px, ${-out}px); }`);
      });
    }
    sheet.replaceSync(rules.join("\n"));
    active = now;
    callout(true);
    if (lit.size) later(LIT_MS);
  }

  // The label on hover or focus: a dot, a leader line, the name in a box, the task beneath; it flips to stay on screen.
  function callout(still = false) {
    if (!layers.call) return;
    layers.call.replaceChildren();
    const a = called && agents.find((x) => x.slug === called);
    const s = called && symbols.get(called);
    if (!a || !s) return;
    const g = el("g", { class: `callout${still ? " still" : ""}` }, layers.call);
    const box = el("g", { class: "bx" }, g);
    const t = el("text", { class: "t" }, box);
    const sub = el("text", { class: "s" }, box);
    t.textContent = a.name.toUpperCase();
    sub.textContent = a.doing;
    const w = t.getComputedTextLength() + 32;
    const wide = Math.max(w, sub.getComputedTextLength() + 12);
    const dir = s.x + 90 + wide > W - 8 && s.x > W / 2 ? -1 : 1;
    const ex = s.x + dir * (small() ? 26 : 58);
    const ey = Math.max(28, s.y - 62);
    const hx = ex + dir * 26;
    const X = Math.max(6, Math.min(dir > 0 ? hx : hx - w, W - wide - 6));
    el("circle", { class: "dot", cx: s.x, cy: s.y, r: 6 }, g);
    el("path", { d: `M${s.x} ${s.y}L${ex} ${ey}L${dir > 0 ? X : X + w} ${ey}`, pathLength: 1 }, g);
    const r = el("rect", { class: "b", x: X, y: ey - 19, width: w, height: 38 });
    box.prepend(r);
    t.setAttribute("x", X + 16);
    t.setAttribute("y", ey + 6);
    el("rect", { class: "tick", x: X + 1, y: ey + 27, width: 2.5, height: 19 }, box);
    sub.setAttribute("x", X + 9);
    sub.setAttribute("y", ey + 41);
  }

  return {
    redraw,
    draw,
    setGraph(graph) {
      if (ix && ix.project !== graph.project) lit.clear();
      ix = indexGraph(graph);
      redraw();
    },
    setAgents(list) {
      const same = list.map((a) => a.slug).join() === agents.map((a) => a.slug).join();
      agents = list;
      if (!ix || !layers.agents) return;
      if (same) callout(true);
      else {
        drawAgents();
        draw();
      }
    },
    skipped(acts) {
      if (!ix) return;
      for (const a of acts) {
        const to = resolve(ix, a);
        if (to && to.file) lit.set(to.file, Date.now() + LIT_MS);
      }
    },
  };
}
