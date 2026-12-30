// ★ Where everything on the graph sits (commit 23a), and nothing else decides a place. Pure: no DOM, and the same input always gives
// the same places. Ported from docs/design/workspace-prototype.html.
//
// Folders and their files go round the edge: a row along the top, a row along the bottom, and columns between them. The agents share
// what's left in the middle. ★ No agent, with its arrows at full size, touches a file, a folder, a folder's name, another agent, or
// what the page lays over the graph. When it's tight, agents get smaller, never closer.
import { fit } from "./names.js";
import { BIG, LANE, MARGIN, REACH, dist } from "./routes.js";

export const ORCHESTRATOR = "orchestrator"; // in the middle, and bigger than the others
export const FILE = 8; // how big a file is while something uses it
const EDGE = 12; // px: what's drawn keeps from the edge of the stage
const NAME = 24; // px above a folder that its name takes
const FAN = [-20, 200].map((d) => (d * Math.PI) / 180); // files hang beside and below their folder; its name is above
const GOLDEN = (Math.sqrt(5) - 1) / 2;
const NEAREST = 14; // px from a folder to its nearest file
const LEAST = 0.16; // the smallest an agent is drawn
const BIG_STEP = 0.1; // how it looks for the biggest size that fits
const STEP = 0.025;
const ROUNDS = 140; // of pushing apart, for one size
const AIRY = [90, 64]; // px between two agents when there's room: a line can turn more gently there

// How far a folder's files reach, if there's room: about the same space for each. In steps, so one more file rarely moves an agent.
const wants = (files) => Math.max(20, Math.ceil(Math.sqrt(NEAREST ** 2 + 44 * files) / 8) * 8);

// Folders round the edge, clockwise from the top left. A folder's place depends on which folders there are and on its own files.
export function edge(folders, W, H, lids = []) {
  const n = folders.length;
  const most = Math.max(20, Math.min(64, H * 0.13, W * 0.12));
  const lid = (test) => lids.filter(test);
  const from = Math.max(EDGE, ...lid((b) => b.y < 60 && b.x < W / 2).map((b) => b.x + b.w + 8)); // the top row starts beside what's there
  const to = Math.min(W - EDGE, ...lid((b) => b.y < 60 && b.x >= W / 2).map((b) => b.x - 8));
  const wideLid = lid((b) => b.y > H - 60 && b.w > W / 2); // on a phone the legend is as wide as the row
  const end = Math.min(W - EDGE, ...lid((b) => b.y > H - 60 && b.x >= W / 2 && b.w <= W / 2).map((b) => b.x - 8));
  const floor = Math.min(H - EDGE, ...wideLid.map((b) => b.y - 4));
  const high = [EDGE + NAME + most + 10, floor - most - NAME - 10]; // where the columns are, between the rows
  const left = Math.max(high[0], ...lid((b) => b.x < W / 2 && b.y < 60).map((b) => b.y + b.h + 10));
  const lengths = [to - from, Math.max(0, high[1] - high[0]), end - EDGE, Math.max(0, high[1] - left)];
  const whole = lengths.reduce((a, b) => a + b, 0);
  const share = lengths.map((l) => (n * l) / whole);
  const count = share.map(Math.floor);
  const rest = share.map((s, i) => [s - count[i], i]).sort((a, b) => b[0] - a[0] || a[1] - b[1]);
  for (let k = 0; count.reduce((a, b) => a + b, 0) < n; k += 1) count[rest[k % 4][1]] += 1;
  const out = new Map();
  let at = 0;
  count.forEach((many, side) => {
    const slot = lengths[side] / Math.max(1, many);
    const row = side % 2 === 0;
    for (let i = 0; i < many; i += 1, at += 1) {
      const f = folders[at];
      const r = Math.max(NEAREST, Math.min(most, wants(f.files.length), row ? slot / 2 - 4 : slot - NAME - 6));
      const mid = slot * (i + 0.5);
      const down = (v) => v + (NAME - r) / 2; // the name above it and the files below it, together in the middle of their slot
      const [x, y] = [[from + mid, EDGE + NAME], [W - EDGE - r, down(high[0] + mid)], [end - mid, floor - r], [EDGE + r, down(high[1] - mid)]][side];
      out.set(f.id, { x: Math.max(EDGE + r, Math.min(W - EDGE - r, x)), y: Math.max(EDGE + NAME, Math.min(floor - r, y)), r });
    }
  });
  return out;
}

// A folder's files, from its own place outwards: evenly spread over the space it has.
export function files(folder, { x, y, r }) {
  const n = folder.files.length;
  return folder.files.map((f, k) => {
    const far = Math.sqrt(NEAREST ** 2 + (r ** 2 - NEAREST ** 2) * (n > 1 ? k / (n - 1) : 0.4));
    const a = FAN[0] + (FAN[1] - FAN[0]) * ((0.5 + k * GOLDEN) % 1);
    return [f.id, [x + Math.cos(a) * far, y + Math.sin(a) * far]];
  });
}

// What an agent keeps clear of: points with a size, and boxes. A folder's files are the shape they fill, not each one, so an
// agent stays where it is when a folder gets one more.
function clearOf(places, names, lids) {
  const points = [];
  for (const { x, y, r } of places.values()) {
    points.push([x, y, FILE + 6]);
    for (let k = 0; k <= 16; k += 1) {
      const a = FAN[0] + ((FAN[1] - FAN[0]) * k) / 16;
      for (const far of r > 40 ? [r, r * 0.6] : [r]) points.push([x + Math.cos(a) * far, y + Math.sin(a) * far, FILE + 6]);
    }
  }
  return { points, boxes: [...names, ...lids] };
}

// Three ways to sit down before anyone is pushed: round the middle, in two rows, and in two rows closer to the edge.
function starts(n, W, H, [top, bottom], keep) {
  const [cx, cy] = [W / 2, (top + bottom) / 2];
  const ry = Math.max(24, (bottom - top) / 2 - keep);
  return [
    (i) => { const t = -Math.PI / 2 + ((i + 0.5) * 2 * Math.PI) / n; return [cx + W * 0.3 * Math.cos(t), cy + ry * Math.sin(t)]; },
    (i) => [W * (0.14 + (0.72 * (i + 0.5)) / n), cy + (i % 2 ? 1 : -1) * ry * 0.55],
    (i) => [W * (0.14 + (0.72 * (i + 0.5)) / n), cy + (i % 2 ? 1 : -1) * ry * 0.95],
  ];
}

// Swaps two agents' seats for as long as that brings them, together, nearer to the files they're for.
export function seat(slugs, spots, want) {
  const who = [...slugs];
  const cost = (slug, i) => dist(want.get(slug), spots[i]);
  for (let again = true, round = 0; again && round < 60; round += 1) {
    again = false;
    for (let i = 0; i < who.length; i += 1) {
      for (let j = i + 1; j < who.length; j += 1) {
        if (cost(who[i], j) + cost(who[j], i) >= cost(who[i], i) + cost(who[j], j) - 0.5) continue;
        [who[i], who[j]] = [who[j], who[i]];
        again = true;
      }
    }
  }
  return who;
}

// Pushes everyone clear of everything. True once nothing touches.
function settle(at, keeps, { points, boxes }, W, H, lane) {
  let before = Infinity;
  for (let round = 0; round < ROUNDS; round += 1) {
    let bad = 0; // how far, together, they still have to go
    for (let i = 0; i < at.length; i += 1) {
      const p = at[i];
      const keep = keeps[i];
      const away = (x, y, least, give) => {
        const d = Math.hypot(x, y) || 1;
        if (d >= least - 0.01) return;
        bad += least - d;
        p[0] += (x / d) * (least - d) * give;
        p[1] += ((x || y ? y : 1) / d) * (least - d) * give;
      };
      for (const [x, y, r] of points) {
        const dx = p[0] - x;
        const dy = p[1] - y;
        const least = keep + r;
        if (dx < least && -dx < least && dy < least && -dy < least) away(dx, dy, least, 0.6);
      }
      for (const b of boxes) {
        const dx = p[0] - Math.max(b.x, Math.min(b.x + b.w, p[0]));
        const dy = p[1] - Math.max(b.y, Math.min(b.y + b.h, p[1]));
        if (dx || dy) away(dx, dy, keep + 2, 0.6);
        else away(0, p[1] < H / 2 ? 1 : -1, keep + 2, 1); // its middle is under it
      }
      for (let j = i + 1; j < at.length; j += 1) {
        const q = at[j];
        const x = q[0] - p[0];
        const y = q[1] - p[1];
        const d = Math.hypot(x, y) || 1;
        const least = keep + keeps[j] + lane;
        if (d >= least - 0.01) continue;
        bad += least - d;
        const f = (least - d) / 2 / d;
        p[0] -= x * f;
        p[1] -= y * f;
        q[0] += x * f;
        q[1] += y * f;
      }
      for (const [d, size] of [[0, W], [1, H]]) {
        const v = Math.max(keep, Math.min(size - keep, p[d]));
        if (Math.abs(v - p[d]) > 0.01) bad += Math.abs(v - p[d]);
        p[d] = v;
      }
    }
    if (!bad) return true;
    if (round % 20 === 19) { // it isn't getting there: a smaller size will
      if (bad > before * 0.85) return false;
      before = bad;
    }
  }
  return false;
}

// `folders`: [{id, files, w, up}], in order; `w` is how wide its name is, and `up` how far above it. `agents`: slug -> how many of
// each folder's files it's for. `lids`: the boxes of what lies over the graph.
// Returns {folders: id -> {x, y, r}, files: id -> [x, y], agents: slug -> [x, y], names: the folders whose name has room, size}.
export function seats({ W, H, folders, agents, lids = [] }) {
  const places = edge(folders, W, H, lids);
  const spots = new Map(folders.flatMap((f) => files(f, places.get(f.id))));
  const named = fit(folders.map((f) => ({ id: f.id, rank: 2, x: places.get(f.id).x, y: places.get(f.id).y, w: f.w, up: f.up })), W, H, lids);
  const clear = clearOf(places, [...named.values()].map((n) => n.box), lids);
  const slugs = Object.keys(agents);
  const ring = slugs.filter((s) => s !== ORCHESTRATOR);
  const all = slugs.includes(ORCHESTRATOR) ? [ORCHESTRATOR, ...ring] : ring;
  const want = new Map(ring.map((s) => {
    const mine = Object.entries(agents[s]).filter(([id]) => places.has(id));
    const many = mine.reduce((t, [, n]) => t + n, 0);
    return [s, many ? [0, 1].map((d) => mine.reduce((t, [id, n]) => t + n * places.get(id)[d ? "y" : "x"], 0) / many) : [W / 2, H / 2]];
  }));
  // the open space between the rows, for sitting down in
  const [tops, bottoms] = [[], []];
  for (const p of places.values()) (p.y < H / 2 ? tops : bottoms).push(p.y < H / 2 ? p.y + p.r : p.y - NAME);
  const inner = [Math.min(H * 0.4, median(tops, 0)), Math.max(H * 0.6, median(bottoms, H))];
  const big = W < 640 ? 0.62 : ring.length > 6 ? 0.8 : 1;
  const sat = (size, anyway = false) => { // everyone in place at this size, or null
    const keep = (s) => REACH * size * (s === ORCHESTRATOR ? BIG : 1) + MARGIN;
    const keeps = all.map(keep);
    const ways = starts(ring.length, W, H, inner, keep(ring[0]));
    for (const [start, lane] of [...AIRY, LANE].flatMap((lane) => ways.map((s) => [s, lane]))) { // further apart if there's room
      const spot = ring.map((_, i) => start(i));
      const who = seat(ring, spot, want); // near their files first, so that they're pushed the least
      const at = all.map((s) => (s === ORCHESTRATOR ? [W / 2, (inner[0] + inner[1]) / 2] : [...spot[who.indexOf(s)]]));
      if (!settle(at, keeps, clear, W, H, lane) && !(anyway && lane === LANE)) continue;
      const rest = at.slice(all.length - ring.length); // they're all one size, so any two can still change seats
      const last = seat(ring, rest, want);
      return { folders: places, files: spots, names: new Set(named.keys()), size, agents: new Map(all.map((s, i) => [s, s === ORCHESTRATOR ? at[i] : rest[last.indexOf(s)]])) };
    }
    return null;
  };
  // The biggest that fits: down in big steps, then up again in small ones.
  let size = big;
  let found = sat(size);
  while (!found && size > LEAST) found = sat(size = Math.max(LEAST, size - BIG_STEP));
  if (!found) return sat(LEAST, true);
  for (let more = Math.min(big, size + BIG_STEP - STEP); size < big && more > size + STEP / 2; more -= STEP) {
    const better = sat(more);
    if (better) return better;
  }
  return found;
}

function median(list, or) {
  const v = [...list].sort((a, b) => a - b);
  return v.length ? v[Math.floor(v.length / 2)] : or;
}
