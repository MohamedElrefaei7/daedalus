// The workspace's graph (commit 17b): folders and files round the edge, agents in the middle, each with an arrow per action.
// ★ Every position comes from the server's layout module; this file only scales it to the stage and draws. Text is
// always set with textContent. Moving parts are placed by SVG attributes, one frame at a time (the CSP allows no inline style).
import { indexGraph, resolve } from "./targets.js";
import { chosen } from "./choose.js";
import { SHAPE, aim, createArrows, hub, move, short, sizeOf } from "./turn.js";
import { connect } from "./wires.js";

const NS = "http://www.w3.org/2000/svg";
const LIT_MS = 700; // how long a skipped file stays lit
const EDGE = 16;
const RAD = Math.PI / 180;
const HOLD = 62; // where a line ends at an agent
const COLOUR = { write: "write", ask: "ask", answer: "ask" }; // everything else is a kind of reading

// The symbol standing still, for the top bar.
export function symbol(doc, parent) {
  const el = (tag, attrs) => {
    const e = doc.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
    parent.append(e);
  };
  el("circle", { class: "ring", r: 18 });
  for (const a of [-45, 135]) el("polygon", { class: "arr", points: SHAPE, transform: `rotate(${a})` });
}

export function createGraph({ doc, svg, still, feed, onAgent, onPress, onUnknown, later }) {
  const layers = {};
  let ix = null;
  let agents = []; // the server's cards
  let W = 0;
  let H = 0;
  const nodes = new Map(); // file or folder id -> {g, shape, label, x, y}
  const symbols = new Map(); // agent -> {x, y, to, drawn: arrow -> {el, last}, acts}
  const arrows = new Map(); // agent -> turn.js's state; kept over a redraw, so an arrow turns on from where it was
  let wires = new Map(); // key -> what a line runs between (wires.js)
  const beams = new Map(); // key -> {el, age}
  const lit = new Map(); // skipped files -> until when
  let active = new Set(); // what is lit or coloured now, to put out next time
  let called = null; // the agent whose label shows, and whose files are lit
  let choosing = false; // he's choosing what Claude sees (choose.js)
  let seen = null; // Claude's set, as the server says it is
  const opened = new Set(); // folders too big to draw, opened while choosing

  const el = (tag, attrs, parent) => {
    const e = doc.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs || {})) e.setAttribute(k, v);
    if (parent) parent.append(e);
    return e;
  };
  const closed = (f) => f.collapsed && !(choosing && opened.has(f.id));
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

  // Works from the keyboard as well as the mouse.
  function press(g, go) {
    g.addEventListener("click", go);
    if (!choosing) return;
    g.setAttribute("tabindex", 0);
    g.setAttribute("role", "button");
    g.addEventListener("keydown", (e) => {
      if (e.key !== "Enter" && e.key !== " ") return;
      e.preventDefault();
      go();
    });
  }

  function why(n, id) { // under a chosen file's name: why it's there
    layers.tips.replaceChildren();
    if (!n || !choosing || !seen || !seen.files[id]) return;
    const anchor = n.x > W * 0.7 ? "end" : n.x < W * 0.3 ? "start" : "middle";
    el("text", { class: "why", x: n.x, y: n.y + 38, "text-anchor": anchor }, layers.tips).textContent = seen.files[id];
  }

  // What Claude sees stands out. ★ From the server's set alone: a press never colours anything by itself.
  function showSeen() {
    for (const [id, n] of nodes) {
      const how = choosing ? chosen(ix, seen, id) : "";
      n.g.classList.toggle("set", how === "all");
      n.g.classList.toggle("some", how === "some");
      if (!choosing) continue;
      label(n);
      n.g.setAttribute("aria-label", n.name);
      if (n.all) {
        n.all.textContent = how === "all" ? "Take all out" : "Add all";
        n.all.setAttribute("aria-label", `${n.all.textContent}: ${n.name}`);
      } else n.g.setAttribute("aria-pressed", how === "all" ? "true" : how ? "mixed" : "false");
    }
  }

  function node(id) {
    if (nodes.has(id)) return nodes.get(id);
    const file = ix.files.get(id);
    const folder = file ? null : ix.folders.get(id);
    const [x, y] = place(id);
    const g = el("g", { class: `n${folder ? " fold" : ""}${folder && folder.collapsed ? " many" : ""}` }, layers.nodes);
    const half = folder && folder.collapsed ? 13 : 6;
    g.dataset.id = id;
    const shape = folder
      ? el("rect", { class: "nd", x: x - half, y: y - half, width: half * 2, height: half * 2, rx: 3 }, g)
      : el("circle", { class: "nd", cx: x, cy: y, r: 4 }, g);
    const n = { g, shape, x, y, name: (file || folder).name, label: null, file: !!file };
    press(g, () => onPress(id));
    if (folder) {
      label(n);
      n.label.setAttribute("y", y - half - 5);
      el("circle", { class: "grab", cx: x, cy: y, r: 16 }, g);
      if (choosing && folder.collapsed) { // ★ pressing it opens it; adding all of it is a control of its own
        n.all = el("text", { class: "all", x, y: y + half + 17, "text-anchor": "middle" }, layers.nodes);
        n.all.dataset.id = `all ${id}`;
        press(n.all, () => onPress(id, true));
      }
    } else {
      el("circle", { class: "grab", cx: x, cy: y, r: 9 }, g);
      if (file.note) g.classList.add("note");
      g.addEventListener("pointerenter", () => {
        label(n);
        why(n, id);
        if (layers.nodes.lastChild !== g && !g.contains(doc.activeElement)) layers.nodes.append(g); // moving it would lose the focus
      });
      g.addEventListener("pointerleave", () => why(null));
      g.addEventListener("focus", () => why(n, id));
      g.addEventListener("blur", () => why(null));
    }
    nodes.set(id, n);
    return n;
  }

  function redraw() {
    if (!ix) return;
    W = svg.clientWidth;
    H = svg.clientHeight;
    if (!W || !H) return;
    const focused = svg.contains(doc.activeElement) ? doc.activeElement.dataset.id : null;
    svg.replaceChildren();
    svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
    nodes.clear();
    symbols.clear();
    active = new Set();
    for (const name of ["links", "beams", "nodes", "agents", "call", "tips"]) layers[name] = el("g", { class: name }, svg);
    const line = (a, b) => el("line", { class: "lk", x1: a[0], y1: a[1], x2: b[0], y2: b[1] }, layers.links);
    for (const f of ix.graph.folders) {
      node(f.id);
      if (closed(f)) continue; // ★ one shape with a count: only its active files appear
      for (const file of f.files) {
        const n = node(file.id);
        line(place(f.id), [n.x, n.y]);
      }
    }
    for (const [a, b] of ix.graph.links) line(place(a), place(b));
    drawAgents();
    draw();
    if (focused) [...svg.querySelectorAll("[data-id]")].find((x) => x.dataset.id === focused)?.focus();
  }

  const spot = (x, y) => `translate(${x} ${y}) scale(${small() ? 0.62 : 1})`;

  // When another agent joins, the rest move round to their new places instead of jumping there.
  function slide(dt) {
    let moved = false;
    for (const s of symbols.values()) {
      const [dx, dy] = [s.to[0] - s.x, s.to[1] - s.y];
      if (!dx && !dy) continue;
      const part = still.matches || Math.hypot(dx, dy) < 0.5 ? 1 : Math.min(1, dt * 5);
      [s.x, s.y] = [s.x + dx * part, s.y + dy * part];
      s.g.setAttribute("transform", spot(s.x, s.y));
      moved = true;
    }
    if (moved) draw(); // every line's end moves with them
  }

  function drawAgents() {
    if (!layers.agents) return;
    layers.agents.replaceChildren();
    layers.beams.replaceChildren();
    beams.clear();
    const was = new Map([...symbols].map(([slug, s]) => [slug, [s.x / W, s.y / H]]));
    symbols.clear();
    for (const a of agents) {
      const at = ix.graph.agents[a.slug];
      if (!at) continue;
      const to = [at[0] * W, at[1] * H];
      const from = was.get(a.slug);
      const [x, y] = from ? [from[0] * W, from[1] * H] : to; // it slides from where it was
      const g = el("g", { class: "ag", transform: spot(x, y), tabindex: 0, role: "button", "aria-label": `${a.name}: open its window` }, layers.agents);
      el("circle", { class: "hit", r: 56 }, g);
      el("circle", { class: "ring", r: 18 }, g);
      if (!arrows.has(a.slug)) arrows.set(a.slug, createArrows());
      symbols.set(a.slug, { g, x, y, to, drawn: new Map(), acts: new Map() });
      g.dataset.id = `agent ${a.slug}`;
      const show = () => { if (called !== a.slug) { called = a.slug; draw(); callout(); } };
      const hide = () => { if (called === a.slug) { called = null; draw(); } };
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

  function mark(id, cls, now, r = 8) {
    const n = node(id);
    n.g.classList.add(...cls);
    if (n.file) n.shape.setAttribute("r", r);
    label(n);
    if (!n.g.contains(doc.activeElement)) layers.nodes.append(n.g); // on top
    now.add(id);
  }

  function draw() {
    if (!ix || !layers.beams) return;
    for (const id of active) {
      const n = nodes.get(id);
      if (!n) continue;
      n.g.classList.remove("on", "lit", "mem", "act-read", "act-write", "act-ask");
      const f = ix.files.get(id);
      if (n.file) n.shape.setAttribute("r", 4);
      if (f && closed(ix.folders.get(f.folder))) { // it only appears while it's active
        n.g.remove();
        nodes.delete(id);
      }
    }
    const now = new Set();
    const time = Date.now();
    for (const [id, until] of lit) {
      if (until <= time) lit.delete(id);
      else mark(id, ["lit"], now);
    }
    // ★ The files the agent he points at is working from: exactly the server's list, whatever it's doing this second.
    const from = called && !choosing ? agents.find((a) => a.slug === called)?.from.files || [] : [];
    for (const id of from) if (ix.files.has(id)) mark(id, ["mem"], now, 6);
    const own = new Map();
    for (const [slug, s] of symbols) {
      own.set(slug, []);
      const card = agents.find((a) => a.slug === slug);
      const acts = card && card.asking ? [{ span: "you", kind: "ask", target: "mohamed", target_kind: "agent" }] : feed.of(slug).view();
      for (const act of acts) {
        const to = resolve(ix, act);
        if (to && to.unknown) onUnknown(act.target);
        if (!to || (to.agent && !symbols.has(to.agent))) continue;
        const end = to.you ? [ix.graph.you[0] * W, ix.graph.you[1] * H] : to.agent ? [symbols.get(to.agent).x, symbols.get(to.agent).y] : place(to.file || to.folder);
        const colour = COLOUR[act.kind] || "read";
        own.get(slug).push({ key: act.span, colour, end, agent: to.agent });
        if (to.file) mark(to.file, ["on", `act-${colour}`], now);
        if (to.folder) mark(to.folder, ["on", `act-${colour}`], now);
      }
    }
    const all = connect(own);
    wires = all.wires;
    for (const [slug, s] of symbols) {
      s.acts = new Map(all.arrows.get(slug).map((a) => [a.key, a]));
      const toward = (a) => (a.agent ? [symbols.get(a.agent).x, symbols.get(a.agent).y] : a.end);
      aim(arrows.get(slug), [...s.acts.values()].map((a) => {
        const [x, y] = toward(a);
        return { key: a.key, angle: Math.atan2(y - s.y, x - s.x) / RAD };
      }));
    }
    active = now;
    showSeen();
    callout(true);
    if (lit.size) later(LIT_MS);
  }

  // One frame: every arrow moves a little, and every line starts at its arrow's tip.
  function frame(dt) {
    if (!layers.beams) return;
    slide(dt);
    const k = small() ? 0.62 : 1;
    for (const [slug, s] of symbols) {
      const state = arrows.get(slug);
      move(state, dt, still.matches);
      for (const [r, d] of s.drawn) {
        if (state.arrows.includes(r)) continue;
        d.el.remove();
        s.drawn.delete(r);
      }
      for (const r of state.arrows) {
        let d = s.drawn.get(r);
        if (!d) {
          d = { el: el("polygon", { points: SHAPE }, s.g), last: "" };
          s.drawn.set(r, d);
        }
        const a = r.key === null ? null : s.acts.get(r.key);
        const size = sizeOf(r.half);
        const H0 = hub(r.half);
        const placed = `rotate(${r.ang.toFixed(2)}) translate(${H0.toFixed(2)}) scale(${size.toFixed(4)}) translate(${-H0.toFixed(2)})`;
        if (placed !== d.last) d.el.setAttribute("transform", d.last = placed);
        const cls = `arr${a ? ` act-${a.colour}` : ""}`;
        if (d.el.getAttribute("class") !== cls) d.el.setAttribute("class", cls);
      }
    }
    lines(dt, k);
  }

  // Where an agent's arrow for this ends, and which way it points; null when it has none.
  function tip(slug, key, k) {
    const s = symbols.get(slug);
    const r = s && arrows.get(slug).arrows.find((x) => x.key === key);
    if (!r) return null;
    const [ux, uy] = [Math.cos(r.ang * RAD), Math.sin(r.ang * RAD)];
    const far = (hub(r.half) + (55.4 - hub(r.half)) * sizeOf(r.half) + 6) * k;
    return { at: [s.x + ux * far, s.y + uy * far], out: [ux, uy], off: Math.abs(short(r.ang, r.to)) };
  }

  // Every line, from its arrow's tip to its file, or to the tip of the other agent's arrow.
  function lines(dt, k) {
    for (const [key, b] of beams) {
      if (wires.get(key)?.colour === b.colour) continue;
      b.el.remove();
      beams.delete(key);
    }
    for (const [key, w] of wires) {
      const from = tip(w.a, w.aKey, k) || (w.b && ringOf(w.b, w.a, k));
      let to = w.b && (tip(w.b, w.bKey, k) || ringOf(w.a, w.b, k));
      if (!from) continue;
      if (!w.b) {
        const { end } = w.act;
        const far = Math.hypot(end[0] - symbols.get(w.a).x, end[1] - symbols.get(w.a).y) || 1;
        to = { at: end.map((v, i) => v - ((v - [symbols.get(w.a).x, symbols.get(w.a).y][i]) / far) * 11), out: null, off: 0 };
      }
      if (!to) continue;
      let b = beams.get(key);
      if (!b) { // reading flows toward the agent, writing toward the file
        b = { el: el("path", { class: `beam act-${w.colour}${w.colour === "read" ? " in" : ""}` }, layers.beams), age: 0, colour: w.colour };
        beams.set(key, b);
      }
      b.age = Math.min(1, b.age + dt * 2.5);
      const c = Math.hypot(to.at[0] - from.at[0], to.at[1] - from.at[1]) * 0.4; // it leaves along the arrow, then curves
      const lean = (e) => e.at.map((v, i) => v + e.out[i] * c);
      b.el.setAttribute("d", to.out ? `M${from.at}C${lean(from)} ${lean(to)} ${to.at}` : `M${from.at}Q${lean(from)} ${to.at}`);
      b.el.setAttribute("opacity", (still.matches ? 1 : b.age * Math.max(0, 1 - Math.max(from.off, to.off) / 40)).toFixed(2));
    }
  }

  // An agent with more to do than it has arrows for: the line ends at its edge.
  function ringOf(other, slug, k) {
    const [s, o] = [symbols.get(slug), symbols.get(other)];
    if (!s || !o) return null;
    const far = Math.hypot(o.x - s.x, o.y - s.y) || 1;
    const out = [(o.x - s.x) / far, (o.y - s.y) / far];
    return { at: [s.x + out[0] * HOLD * k, s.y + out[1] * HOLD * k], out, off: 0 };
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
    frame,
    setGraph(graph) {
      if (ix && ix.project !== graph.project) lit.clear();
      ix = indexGraph(graph);
      redraw();
    },
    index: () => ix,
    setSeen(to) {
      seen = to;
      if (layers.nodes) showSeen();
    },
    setChoosing(to) {
      if (to === choosing) return;
      choosing = to;
      opened.clear();
      redraw();
    },
    toggle(id) { // a folder too big to draw
      if (!opened.delete(id)) opened.add(id);
      redraw();
    },
    setAgents(list) {
      const same = list.map((a) => a.slug).join() === agents.map((a) => a.slug).join();
      agents = list;
      if (!ix || !layers.agents) return;
      ix.graph.agents = Object.fromEntries(list.map((a) => [a.slug, a.at])); // the layout's, for whoever is here now
      if (same) draw();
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
