// The workspace's graph (commit 17b): folders and files round the edge, agents in the middle, each with an arrow per action.
// ★ Every position comes from seats.js; this file only draws. Text is always set with textContent. Moving parts are placed by SVG attributes, one frame at a time (the CSP allows no inline style).
import { indexGraph, resolve } from "./targets.js";
import { chosen } from "./choose.js";
import { LINE, RANK, cut, fit, hint, wrap } from "./names.js";
import { BIG, REACH, circle, createRouter, path } from "./routes.js";
import { ORCHESTRATOR, seats } from "./seats.js";
import { SHAPE, aim, createArrows, hub, move, resting, short, sizeOf } from "./turn.js";
import { connect, pair } from "./wires.js";

const NS = "http://www.w3.org/2000/svg";
const LIT_MS = 700; // how long a skipped file stays lit
const RAD = Math.PI / 180;
const FADE_S = 0.1; // a third of the time the other lines take to step back
const DIM = 0.1;
const STEPS = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: 9, ArrowDown: 9 };
const NAME = 13; // px, as .nl in the stylesheet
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

export function createGraph({ doc, svg, still, feed, onAgent, onPress, onUnknown, onHidden = () => {}, later, router = createRouter() }) {
  const layers = {};
  let ix = null;
  let agents = []; // the server's cards
  let W = 0;
  let H = 0;
  const nodes = new Map(); // file or folder id -> {g, shape, label, x, y}
  const symbols = new Map(); // agent -> {x, y, to, drawn: arrow -> {el, last}, acts}
  const arrows = new Map(); // agent -> turn.js's state; kept over a redraw, so an arrow turns on from where it was
  let wires = new Map(); // key -> what a line runs between (wires.js)
  const beams = new Map(); // key -> {el, age, dim}
  const roads = new Map(); // the faint lines between folders: key -> its path, once its way round the agents is known
  let pairs = new Map(); // folder -> folder, once each: any file in one links to any file in the other
  let big = 1; // how big an agent is drawn: as big as leaves room for lines between them
  const lit = new Map(); // skipped files -> until when
  let active = new Set(); // what is lit or coloured now, to put out next time
  let called = null; // the agent whose label shows, and whose files are lit
  let choosing = false; // he's choosing what Claude sees (choose.js)
  let seen = null; // Claude's set, as the server says it is
  const opened = new Set(); // folders too big to draw, opened while choosing
  let pointed = null; // the file or folder under the pointer, or with the focus
  let over = []; // the boxes of what shows on hover: no name shows beneath them
  let covers = []; // and the boxes of what the page puts over the graph
  let lids = []; // those of them that are always there: nothing sits beneath them
  let seated = null; // seats.js's answer, and what it was asked
  const widths = new Map(); // font -> text -> px
  let pen = null;

  const el = (tag, attrs, parent) => {
    const e = doc.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs || {})) e.setAttribute(k, v);
    if (parent) parent.append(e);
    return e;
  };
  const closed = (f) => f.collapsed && !(choosing && opened.has(f.id));
  const HALF = (f) => (f.collapsed ? 13 : 6); // px: a folder's own square

  // ★ Asked again only when the stage, the folders, the roster or what lies over the graph changed: never because work started.
  function sit() {
    const most = Math.min(260, W - 8);
    const folders = ix.graph.folders.map((f) => ({ id: f.id, files: f.files, w: measure(cut(f.name, most, measure)), up: HALF(f) + 5 }));
    const near = Object.fromEntries(agents.map((a) => [a.slug, ix.graph.agents[a.slug] || {}])); // one that has just joined: the graph is on its way
    const sig = JSON.stringify([W, H, folders.map((f) => [f.id, f.w, f.files.map((x) => x.id)]), near, lids]);
    if (seated?.sig !== sig) seated = { sig, ...seats({ W, H, folders, agents: near, lids }) };
  }
  // Agents and folders each have their own ids: an agent called docs isn't the folder docs.
  function place(id) {
    if (ix.files.has(id)) return seated.files.get(id);
    const f = seated.folders.get(id);
    return [f.x, f.y];
  }

  // How wide a text is, without laying the page out: 2,000 names are measured once each.
  function measure(text, font = `600 ${NAME}px system-ui, -apple-system, "Segoe UI", sans-serif`) {
    let known = widths.get(font);
    if (!known) widths.set(font, known = new Map());
    let wide = known.get(text);
    if (wide === undefined) {
      pen = pen || doc.createElement("canvas").getContext("2d");
      pen.font = font;
      known.set(text, wide = Math.ceil(pen.measureText(text).width) + 1);
    }
    return wide;
  }

  // ★ Which names show, worked out afresh whenever something is lit, chosen or pointed at (names.js).
  function names() {
    const most = Math.min(260, W - 8);
    const list = [];
    let without = 0;
    const taken = [...over, ...covers];
    for (const [id, n] of nodes) {
      const c = n.g.classList;
      if (n.all) taken.push({ x: n.x - measure("Take all out") / 2, y: n.y + n.half + 4, w: measure("Take all out"), h: 17 });
      const rank = ["on", "lit", "mem", "tie"].some((k) => c.contains(k)) ? RANK.active : choosing && c.contains("set") ? RANK.chosen
        : n.file ? (choosing ? RANK.rest : null) : RANK.folder;
      if (id === pointed && over.some((b) => !b.agent)) continue; // it has its whole name, on its own background
      if (rank === null) continue;
      if (rank === RANK.folder && !seated.names.has(id)) { // there's no room for it, and an agent may sit where it would be
        without += 1;
        continue;
      }
      if (n.cut === undefined || n.most !== most) [n.cut, n.most] = [cut(n.name, most, measure), most];
      list.push({ id, rank, x: n.x, y: n.y, w: measure(n.cut), up: n.file ? 0 : n.half + 5, either: n.file && c.contains("tie") });
    }
    const shown = fit(list, W, H, taken);
    for (const [id, n] of nodes) {
      const at = shown.get(id);
      n.g.classList.toggle("named", !!at);
      if (!at) continue;
      if (!n.label) n.label = el("text", { class: "nl" }, n.g);
      if (n.label.textContent !== n.cut) n.label.textContent = n.cut;
      n.label.setAttribute("x", at.x);
      n.label.setAttribute("y", at.y);
    }
    onHidden(choosing ? without + list.length - shown.size : 0);
    return shown;
  }

  // ★ The whole name of what he points at, and why it's in the set, on its own background and always on the stage.
  function point(id) {
    pointed = id;
    layers.tips.replaceChildren();
    over = over.filter((b) => b.agent);
    trace(choosing ? null : id);
    const n = id && nodes.get(id);
    const reason = n && choosing && seen ? seen.files[id] : "";
    if (n) {
      const max = Math.min(340, W - 24);
      const lines = [...wrap(n.name, max, measure), ...wrap(reason || "", max, measure)];
      const first = lines.length - wrap(reason || "", max, measure).length;
      const busy = [...names()].filter(([other]) => other !== id && ["on", "lit", "mem", "tie", "set"].some((k) => nodes.get(other).g.classList.contains(k))).map(([, at]) => at.box);
      const { box, text } = hint({ x: n.x, y: n.y, up: n.file ? 0 : n.half + 1 }, lines, W, H, measure, busy);
      el("rect", { class: "tipbox", x: box.x, y: box.y, width: box.w, height: box.h, rx: 6 }, layers.tips);
      text.forEach((l, i) => { el("text", { class: i < first ? "tip" : "tip why", x: l.x, y: l.y }, layers.tips).textContent = l.t; });
      over.push(box);
    }
    names();
  }

  // ★ What a file is really linked to: file, folder, folder, file, with the names at both ends (commit 23a). For a folder, all that's in
  // it. The links between files aren't drawn otherwise; the index has every one of them.
  function trace(id) {
    if (layers.trace) layers.trace.replaceChildren();
    for (const n of nodes.values()) n.g.classList.remove("tie");
    if (!id || !layers.trace) return;
    const home = (x) => ix.files.get(x)?.folder ?? x;
    const drawn = new Set();
    const piece = (key, d) => {
      if (!d || drawn.has(key)) return;
      drawn.add(key);
      el("path", { class: "tr", d, "data-tie": key }, layers.trace);
    };
    const straight = (a, b) => `M${place(a)}L${place(b)}`;
    for (const [a, b] of ix.graph.links) {
      if (![a, b, home(a), home(b)].includes(id)) continue;
      for (const x of [a, b]) {
        for (const y of [x, home(x)]) nodes.get(y)?.g.classList.add("tie");
        if (home(x) !== x && nodes.has(x)) piece(x, straight(x, home(x)));
      }
      const key = pairOf(home(a), home(b));
      if (home(a) !== home(b)) piece(key, roads.get(key)?.getAttribute("d") || straight(home(a), home(b)));
    }
  }
  const pairOf = (a, b) => [a, b].sort().join(">");

  // Works from the keyboard as well as the mouse.
  function press(g, go, id = null) {
    g.addEventListener("click", go);
    g.setAttribute("tabindex", choosing || id === ix.graph.folders[0].id ? 0 : -1); // one stop for Tab; the arrow keys go on from there
    g.setAttribute("role", "button");
    g.addEventListener("keydown", (e) => {
      const to = !choosing && id && STEPS[e.key] && step(id, e.key);
      if (to) {
        e.preventDefault();
        node(to).g.focus();
        return;
      }
      if (e.key !== "Enter" && e.key !== " ") return;
      e.preventDefault();
      go();
    });
  }

  // Left and right: the next folder, or the next file in the folder. Down: into the folder. Up: back to it.
  function step(id, key) {
    const file = ix.files.get(id);
    const row = file ? ix.folders.get(file.folder).files : ix.graph.folders;
    if (key === "ArrowDown") return !file && !closed(ix.folders.get(id)) ? ix.folders.get(id).files[0]?.id : null;
    if (key === "ArrowUp") return file ? file.folder : null;
    return row[(row.findIndex((x) => x.id === id) + STEPS[key] + row.length) % row.length]?.id;
  }

  // What Claude sees stands out. ★ From the server's set alone: a press never colours anything by itself.
  function showSeen() {
    for (const [id, n] of nodes) {
      const how = choosing ? chosen(ix, seen, id) : "";
      n.g.classList.toggle("set", how === "all");
      n.g.classList.toggle("some", how === "some");
      if (!choosing) continue;
      n.g.setAttribute("aria-label", n.name);
      if (n.all) {
        n.all.textContent = how === "all" ? "Take all out" : "Add all";
        n.all.setAttribute("aria-label", `${n.all.textContent}: ${n.name}`);
      } else n.g.setAttribute("aria-pressed", how === "all" ? "true" : how ? "mixed" : "false");
    }
    if (pointed) point(nodes.has(pointed) ? pointed : null);
    else names();
  }

  function node(id) {
    if (nodes.has(id)) return nodes.get(id);
    const file = ix.files.get(id);
    const folder = file ? null : ix.folders.get(id);
    const [x, y] = place(id);
    const g = el("g", { class: `n${folder ? " fold" : ""}${folder && folder.collapsed ? " many" : ""}` }, layers.nodes);
    const half = folder ? HALF(folder) : 6;
    g.dataset.id = id;
    const shape = folder
      ? el("rect", { class: "nd", x: x - half, y: y - half, width: half * 2, height: half * 2, rx: 3 }, g)
      : el("circle", { class: "nd", cx: x, cy: y, r: 4 }, g);
    const n = { g, shape, x, y, half, name: (file || folder).name, label: null, file: !!file };
    g.setAttribute("aria-label", n.name);
    press(g, () => onPress(id), id);
    if (folder) {
      el("circle", { class: "grab", cx: x, cy: y, r: 16 }, g);
      if (choosing && folder.collapsed) { // ★ pressing it opens it; adding all of it is a control of its own
        n.all = el("text", { class: "all", x, y: y + half + 17, "text-anchor": "middle" }, layers.nodes);
        n.all.dataset.id = `all ${id}`;
        press(n.all, () => onPress(id, true));
      }
    } else {
      el("circle", { class: "grab", cx: x, cy: y, r: 9 }, g);
      if (file.note) g.classList.add("note");
    }
    for (const on of ["pointerenter", "focus"]) g.addEventListener(on, () => point(id));
    for (const off of ["pointerleave", "blur"]) g.addEventListener(off, () => { if (pointed === id) point(null); });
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
    sit();
    const home = (id) => ix.files.get(id)?.folder ?? id;
    pairs = new Map(ix.graph.links.map(([a, b]) => [home(a), home(b)]).filter(([a, b]) => a !== b).map((p) => [pairOf(...p), p.sort()]));
    nodes.clear();
    symbols.clear();
    active = new Set();
    pointed = null;
    over = [];
    roads.clear();
    beams.clear();
    for (const name of ["links", "trace", "beams", "nodes", "agents", "tips", "call"]) layers[name] = el("g", { class: name }, svg);
    const line = (a, b) => el("line", { class: "lk", x1: a[0], y1: a[1], x2: b[0], y2: b[1] }, layers.links);
    for (const f of ix.graph.folders) {
      node(f.id);
      if (closed(f)) continue; // ★ one shape with a count: only its active files appear
      for (const file of f.files) {
        const n = node(file.id);
        line(place(f.id), [n.x, n.y]);
      }
    }
    drawAgents();
    draw();
    if (focused) [...svg.querySelectorAll("[data-id]")].find((x) => x.dataset.id === focused)?.focus();
  }

  const sizeIs = (slug) => big * (slug === ORCHESTRATOR ? BIG : 1);
  const spot = (slug, x, y) => `translate(${x} ${y}) scale(${sizeIs(slug)})`;

  // ★ The lines go round the agents where they'll rest, so while one slides over they don't have to be worked out again.
  function setWorld() {
    router.setWorld([W, H], new Map([...symbols].map(([slug, s]) => [slug, circle(s.to, sizeIs(slug))])));
    router.setLinks([...pairs].map(([key, [a, b]]) => [key, place(a), place(b), // and round the other folders, where there's room
      [...seated.folders].filter(([id]) => id !== a && id !== b).map(([, f]) => ({ c: [f.x, f.y], r: f.r + 4 }))]));
    for (const t of roads.values()) t.remove();
    roads.clear();
    drawRoads();
  }
  function drawRoads() {
    for (const key of pairs.keys()) {
      const way = !roads.has(key) && router.link(key);
      if (way) roads.set(key, el("path", { class: "lk road", "data-road": key, d: way.length > 2 ? path(way) : `M${way[0]}L${way[1]}` }, layers.links));
    }
  }

  // When another agent joins, the rest move round to their new places instead of jumping there.
  function slide(dt) {
    let moved = false;
    for (const [slug, s] of symbols) {
      const [dx, dy] = [s.to[0] - s.x, s.to[1] - s.y];
      if (!dx && !dy) continue;
      const part = still.matches || Math.hypot(dx, dy) < 0.5 ? 1 : Math.min(1, dt * 5);
      [s.x, s.y] = [s.x + dx * part, s.y + dy * part];
      s.g.setAttribute("transform", spot(slug, s.x, s.y));
      moved = true;
    }
    if (moved) callout(true); // every line's end moves with them, in the same frame
  }

  // An agent's nametag, with the others quieted: from the graph, or from its card (commit 23b).
  function call(slug, on) {
    if (on ? called === slug || !agents.some((a) => a.slug === slug) : called !== slug) return;
    called = on ? slug : null;
    draw();
    if (on) callout(); // again, drawing itself in
  }

  function drawAgents() {
    if (!layers.agents) return;
    layers.agents.replaceChildren();
    layers.beams.replaceChildren();
    beams.clear();
    const was = new Map([...symbols].map(([slug, s]) => [slug, [s.x / W, s.y / H]]));
    symbols.clear();
    sit();
    big = seated.size;
    for (const a of agents) {
      const to = seated.agents.get(a.slug);
      const from = was.get(a.slug);
      const [x, y] = from ? [from[0] * W, from[1] * H] : to; // it slides from where it was
      const g = el("g", { class: "ag", transform: spot(a.slug, x, y), tabindex: 0, role: "button", "aria-label": `${a.name}: open its window` }, layers.agents);
      el("circle", { class: "hit", r: 56 }, g);
      el("circle", { class: "ring", r: 18 }, g);
      if (!arrows.has(a.slug)) arrows.set(a.slug, createArrows());
      symbols.set(a.slug, { g, x, y, to, drawn: new Map(), acts: new Map() });
      g.dataset.id = `agent ${a.slug}`;
      const show = () => call(a.slug, true);
      const hide = () => call(a.slug, false);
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
    setWorld();
  }

  function mark(id, cls, now, r = 8) {
    const n = node(id);
    n.g.classList.add(...cls);
    if (n.file) n.shape.setAttribute("r", r);
    if (!n.g.contains(doc.activeElement)) layers.nodes.append(n.g); // on top
    now.add(id);
  }

  function draw() {
    if (!ix || !layers.beams) return;
    for (const id of active) {
      const n = nodes.get(id);
      if (!n) continue;
      n.g.classList.remove("on", "lit", "mem", "mine", "act-read", "act-write", "act-ask");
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
        const end = to.you ? [W / 2, H] : to.agent ? null : place(to.file || to.folder);
        const colour = COLOUR[act.kind] || "read";
        own.get(slug).push({ key: act.span, colour, end, agent: to.agent });
        const how = ["on", `act-${colour}`, ...(called === slug ? ["mine"] : [])];
        if (to.file) mark(to.file, how, now);
        if (to.folder) mark(to.folder, how, now);
      }
    }
    const all = connect(own);
    wires = all.wires;
    router.setLines(new Map([...wires].map(([key, w]) => [key, { a: w.a, b: w.b, end: w.act?.end }])));
    for (const [slug, s] of symbols) s.acts = new Map(all.arrows.get(slug).map((a) => [a.key, a]));
    settle();
    quiet();
    active = now;
    callout(true);
    showSeen();
    if (lit.size) later(LIT_MS);
  }

  // ★ Every arrow points the way its line sets off (routes.js), once that's known for all of an agent's lines. Then the lines
  // whose arrows rest somewhere else now are given their new shape.
  function settle() {
    const key = (slug, a) => (a.agent ? pair(slug, a.agent) : `${slug}>${a.key}`);
    for (const [slug, s] of symbols) {
      const list = [...s.acts.values()];
      if (router.ready(list.map((a) => key(slug, a)))) aim(arrows.get(slug), list.map((a) => ({ key: a.key, angle: router.leave(key(slug, a), slug) })));
    }
    const rests = new Map([...symbols].map(([slug]) => [slug, resting(arrows.get(slug))]));
    for (const [k, w] of wires) {
      if (!router.ready([k])) continue;
      const end = (slug, act, other) => {
        const r = rests.get(slug).get(act);
        if (r) return tipAt(slug, symbols.get(slug).to, r.ang, r.half);
        return other && !symbols.get(slug).acts.has(act) ? edge(slug, symbols.get(slug).to, router.leave(k, slug)) : null;
      };
      const [s, e] = [end(w.a, w.aKey, w.b), w.b ? end(w.b, w.bKey, w.a) : { p: w.act.end, u: null }];
      if (s && e) router.rest(k, s, e);
    }
  }

  // ★ Pointing at an agent quiets the rest: only it, its lines and files, and whoever it's talking to stay bright.
  function quiet() {
    const solo = called && !choosing && symbols.has(called) ? called : null;
    svg.classList.toggle("solo", !!solo);
    for (const [slug, s] of symbols) s.g.classList.toggle("off", !!solo && slug !== solo && !wires.has(pair(slug, solo)));
  }

  // One frame: every arrow moves a little, and every line starts at its arrow's tip.
  function frame(dt) {
    if (!layers.beams) return;
    slide(dt);
    if (router.waiting() && router.work()) {
      settle();
      drawRoads();
    }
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
    lines(dt);
  }

  // The end of a line at an arrow's tip: {p: where, u: which way the arrow points}.
  function tipAt(slug, at, ang, half) {
    const u = [Math.cos(ang * RAD), Math.sin(ang * RAD)];
    const far = (hub(half) + (55.4 - hub(half)) * sizeOf(half) + 6) * sizeIs(slug);
    return { p: at.map((v, d) => v + u[d] * far), u };
  }
  // An agent with more to do than it has arrows for: the line ends at its edge.
  function edge(slug, at, ang) {
    const u = [Math.cos(ang * RAD), Math.sin(ang * RAD)];
    return { p: at.map((v, d) => v + u[d] * (REACH + 4) * sizeIs(slug)), u };
  }

  // Every line, in its shape, with its ends at the arrows' tips as they are in this frame.
  function lines(dt) {
    for (const [key, b] of beams) {
      if (wires.get(key)?.colour === b.colour) continue;
      b.el.remove();
      beams.delete(key);
    }
    const solo = svg.classList.contains("solo");
    for (const [key, w] of wires) {
      const L = router.line(key, dt, still.matches);
      if (!L) continue;
      let b = beams.get(key);
      const bright = !solo || w.a === called || w.b === called;
      if (!b) { // reading flows toward the agent, writing toward the file
        b = { el: el("path", { class: `beam act-${w.colour}${w.colour === "read" ? " in" : ""}` }, layers.beams), age: 0, colour: w.colour, dim: bright ? 1 : DIM };
        beams.set(key, b);
      }
      b.age = Math.min(1, b.age + dt * 2.5);
      b.dim = still.matches ? (bright ? 1 : DIM) : b.dim + ((bright ? 1 : DIM) - b.dim) * (1 - Math.exp(-dt / FADE_S));
      let turning = 0;
      const shift = [[w.a, w.aKey, L[0]], [w.b, w.bKey, L[L.length - 1]]].map(([slug, act, at]) => {
        const r = slug && arrows.get(slug).arrows.find((x) => x.key === act);
        if (!r) return slug ? [symbols.get(slug).x - symbols.get(slug).to[0], symbols.get(slug).y - symbols.get(slug).to[1]] : [0, 0];
        turning = Math.max(turning, Math.abs(short(r.ang, r.to)));
        const { p } = tipAt(slug, [symbols.get(slug).x, symbols.get(slug).y], r.ang, r.half);
        return [p[0] - at[0], p[1] - at[1]];
      });
      const [[sx, sy], [ex, ey]] = shift;
      if (L !== b.L || sx !== b.sx || sy !== b.sy || ex !== b.ex || ey !== b.ey) { // ★ a line at rest isn't written out again every frame
        Object.assign(b, { L, sx, sy, ex, ey });
        const n = L.length - 1;
        const d = path(L.map((p, i) => {
          const s = (1 - i / n) ** 3;
          const e = (i / n) ** 3;
          return [p[0] + sx * s + ex * e, p[1] + sy * s + ey * e];
        }));
        if (d !== b.d) b.el.setAttribute("d", b.d = d);
      }
      const opacity = ((still.matches ? 1 : b.age * Math.max(0, 1 - turning / 40)) * b.dim).toFixed(2);
      if (opacity !== b.opacity) b.el.setAttribute("opacity", b.opacity = opacity);
    }
  }

  // The label on hover or focus: a dot, a leader line, the name in a box, the task beneath; it flips to stay on screen.
  function callout(still = false) {
    if (!layers.call) return;
    layers.call.replaceChildren();
    over = over.filter((b) => !b.agent);
    const a = called && agents.find((x) => x.slug === called);
    const s = called && symbols.get(called);
    if (!a || !s) return;
    const g = el("g", { class: `callout${still ? " still" : ""}` }, layers.call);
    const box = el("g", { class: "bx" }, g);
    const t = el("text", { class: "t" }, box);
    const mono = (text) => measure(text, "13px ui-monospace, Menlo, Consolas, monospace");
    const lines = wrap(a.doing, Math.min(380, W - 40), mono); // whole, however long the question is
    t.textContent = a.name.toUpperCase();
    const w = Math.min(W - 12, t.getComputedTextLength() + 32);
    const wide = Math.max(w, ...lines.map((x) => mono(x) + 18));
    const dir = s.x + 90 + wide > W - 8 && s.x > W / 2 ? -1 : 1;
    const ex = s.x + dir * REACH * sizeIs(called);
    const ey = Math.max(28, s.y - (REACH + 4) * sizeIs(called));
    const hx = ex + dir * 26;
    const X = Math.max(6, Math.min(dir > 0 ? hx : hx - w, W - wide - 6));
    const under = { x: X, y: ey + 23, w: wide, h: lines.length * LINE + 8 };
    el("circle", { class: "dot", cx: s.x, cy: s.y, r: 6 }, g);
    el("path", { d: `M${s.x} ${s.y}L${ex} ${ey}L${dir > 0 ? X : X + w} ${ey}`, pathLength: 1 }, g);
    const r = el("rect", { class: "b", x: X, y: ey - 19, width: w, height: 38 });
    box.prepend(el("rect", { class: "tipbox", x: under.x, y: under.y, width: under.w, height: under.h, rx: 6 }), r);
    t.setAttribute("x", X + 16);
    t.setAttribute("y", ey + 6);
    el("rect", { class: "tick", x: X + 1, y: ey + 27, width: 2.5, height: lines.length * LINE + 2 }, box);
    lines.forEach((line, i) => { el("text", { class: "s", x: X + 9, y: ey + 41 + i * LINE }, box).textContent = line; });
    g.append(box); // over its own line, which can pass behind it on a narrow stage
    over.push({ x: X, y: ey - 19, w, h: 38, agent: true }, { ...under, agent: true }); // no name shows beneath it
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
    call,
    seated: () => seated,
    // What's drawn, for measuring it: the lines, a line's path, and whether the arrows at its ends are still.
    wires: () => wires,
    beam: (key) => beams.get(key)?.d,
    atRest: (key) => {
      const w = wires.get(key);
      return beams.has(key) && [[w.a, w.aKey], [w.b, w.bKey]].every(([slug, act]) => {
        const r = slug && arrows.get(slug).arrows.find((x) => x.key === act);
        return !r || (Math.abs(short(r.ang, r.to)) < 0.3 && Math.abs(r.v) < 1 && Math.abs(r.half - resting(arrows.get(slug)).get(act).half) < 0.5);
      });
    },
    // In the graph's own pixels: what lies over it now, and which of that is always there.
    setCovers(boxes, always = []) {
      covers = boxes;
      const moved = JSON.stringify(always) !== JSON.stringify(lids);
      lids = always;
      if (moved && layers.nodes) redraw();
      else if (layers.nodes) names();
    },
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
