// Which names on the graph can be read (commit 22d). ★ Two names that show never overlap: they're placed in order (active,
// chosen, under the pointer, folders, everything else), and one that doesn't fit waits until it's pointed at. Then it sits on
// its own background, above everything, and stays on the stage. Pure: widths come from `measure`, so `node --test` runs it.

export const RANK = { active: 0, chosen: 1, folder: 2, rest: 3 };
export const LINE = 17; // from one line of a name to the next
const UP = 13; // how far a line reaches above its baseline
const HIGH = 17;
const GAP = 3; // between two names
const EDGE = 4;
const PAD = 7; // round the text of a tip
const ROW = 24;

const hits = (a, b) => a.x < b.x + b.w + GAP && b.x < a.x + a.w + GAP && a.y < b.y + b.h && b.y < a.y + a.h;
const within = (v, low, high) => Math.max(low, Math.min(Math.max(low, high), v));

// Where a name of this width sits: under a file, above a folder, and always whole on the stage. `y` is its baseline.
export function spot({ x, y, w, up }, W, H) {
  const left = within(x - w / 2, EDGE, W - EDGE - w);
  const base = within(up ? y - up : y + 22, UP + 1, H - 5);
  return { x: left, y: base, box: { x: left, y: base - UP, w, h: HIGH } };
}

// Boxes already on the stage, by the rows they touch, so 2,000 names are compared with their neighbours only.
function rows() {
  const all = new Map();
  const span = (b) => [Math.floor(b.y / ROW), Math.floor((b.y + b.h) / ROW)];
  return {
    add(b) {
      const [from, to] = span(b);
      for (let r = from; r <= to; r += 1) all.set(r, [...(all.get(r) || []), b]);
    },
    free(b) {
      const [from, to] = span(b);
      for (let r = from; r <= to; r += 1) if ((all.get(r) || []).some((u) => hits(b, u))) return false;
      return true;
    },
  };
}

// `names`: [{id, rank, x, y, w, up, either}], `taken`: boxes that are there whatever happens. `either`: above its file or
// beside it will do, if there's no room beneath. Returns what shows: id -> {x, y, box}.
export function fit(names, W, H, taken = []) {
  const used = rows();
  taken.forEach(used.add);
  const out = new Map();
  const inOrder = [[], [], [], []];
  for (const n of names) inOrder[n.rank].push(n);
  for (const n of inOrder.flat()) {
    const at = [n, ...(n.either ? [{ ...n, up: 12 }, ...[1, -1].map((s) => ({ ...n, x: n.x + s * (n.w / 2 + 12), up: -5 }))] : [])]
      .map((s) => spot(s, W, H)).find((s) => used.free(s.box));
    if (!at) continue;
    used.add(at.box);
    out.set(n.id, at);
  }
  return out;
}

// A text in lines no wider than `max`. A word that's too long by itself is broken: a file's name has no spaces.
export function wrap(text, max, measure) {
  const lines = [];
  let line = "";
  for (let word of String(text).split(/\s+/).filter(Boolean)) {
    if (line && measure(`${line} ${word}`) <= max) {
      line += ` ${word}`;
      continue;
    }
    if (line) lines.push(line);
    while (measure(word) > max && word.length > 1) {
      let n = word.length - 1;
      while (n > 1 && measure(word.slice(0, n)) > max) n -= 1;
      lines.push(word.slice(0, n));
      word = word.slice(n);
    }
    line = word;
  }
  return line ? [...lines, line] : lines;
}

// A name cut in its middle, where two long names are most alike.
export function cut(name, max, measure) {
  if (measure(name) <= max) return name;
  let keep = name.length - 1;
  while (keep > 2 && measure(`${name.slice(0, Math.ceil(keep / 2))}…${name.slice(-Math.floor(keep / 2))}`) > max) keep -= 1;
  return `${name.slice(0, Math.ceil(keep / 2))}…${name.slice(-Math.floor(keep / 2))}`;
}

// The box of what shows on hover: below its file (above its folder) if that covers no name in `busy`, else on the other side.
export function hint({ x, y, up }, lines, W, H, measure, busy = []) {
  const w = Math.min(W - 2 * EDGE, Math.max(...lines.map((t) => measure(t))) + 2 * PAD);
  const h = lines.length * LINE + 2 * PAD - 3;
  const left = within(x - w / 2, EDGE, W - EDGE - w);
  const below = { x: left, y: y + 9, w, h };
  const above = { x: left, y: y - (up || 9) - h + 4, w, h };
  const fits = (b) => b.y >= EDGE && b.y + b.h <= H - EDGE;
  const order = up ? [above, below] : [below, above];
  const free = order.find((b) => fits(b) && !busy.some((o) => hits(b, o)));
  const box = free || order.find(fits) || { ...below, y: within(below.y, EDGE, H - EDGE - h) };
  return { box, text: lines.map((t, i) => ({ t, x: box.x + PAD, y: box.y + PAD + UP - 1 + i * LINE })) };
}
