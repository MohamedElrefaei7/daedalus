// Where everything on the Versions tree sits (commit 25b). Pure: it takes the server's tree and a way to measure text, so
// `node --test` runs it. ★ No two names overlap and no line crosses a name: what doesn't fit gets more room, and the page
// scrolls sideways. It never drops anything: what isn't shown is counted in `hidden`, and "Earlier" opens it.
export const SHOWN = 12; // additions
export const LANE = 84; // from one line to the next
export const CURVE = 44; // how wide a line's bend is
const START = 26;
const GAP = 84; // the least between two points
const SMALL = 46; // round one where only notes were saved
const DOT = 15;
const MOST = 230; // px: a longer name is cut, and is whole in the panel
const NAME = 'n', STATE = 's';

export function cut(text, most, measure) {
  if (measure(text, NAME) <= most) return text;
  const all = [...text];
  while (all.length && measure(`${all.join("").trimEnd()}…`, NAME) > most) all.pop();
  return `${all.join("").trimEnd()}…`;
}

// The last additions and everything unfinished. What came before is one point, and a line that began there starts from it.
export function fold(tree, whole = false) {
  const { points, works } = tree;
  let first = 0;
  const adds = points.map((p, i) => (p.what === "notes" || p.what === "start" ? -1 : i)).filter((i) => i >= 0);
  if (!whole && adds.length > SHOWN) first = adds[adds.length - SHOWN];
  if (!first) return { points: points.map((p) => ({ ...p })), works: works.map((w) => ({ ...w })), hidden: 0 };
  const at = (i) => (i < first ? 0 : i - first + 1);
  const kept = works.filter((w) => w.to === null || w.to >= first || w.state === "out");
  return {
    points: [{ key: "earlier", what: "earlier", title: "", day: "", count: first }, ...points.slice(first).map((p) => ({ ...p }))],
    works: kept.map((w) => ({ ...w, from: at(w.from), to: w.to === null || w.to < first ? null : at(w.to) })),
    hidden: first,
  };
}

export function layout({ points, works }, { width = 0, measure, project = "" }) {
  const n = points.length, last = n - 1;
  const small = (i) => ["notes", "start"].includes(points[i]?.what);
  const gap = points.map((_, i) => (i < last ? (small(i) || small(i + 1) ? SMALL : GAP) : GAP));
  const W = works.map((w, i) => {
    const name = cut(w.title, MOST, measure), wide = Math.ceil(Math.max(measure(name, NAME), measure(w.said, STATE)));
    // one that nobody works on is a short line; one that's under way reaches "Now"
    return { ...w, i, name, wide, need: Math.max(24, w.parts.length * DOT + 18), rests: w.to === null && ["aside", "out"].includes(w.state) };
  });
  for (const w of W) if (w.to === last || w.to === null) gap[last] = Math.max(gap[last], w.to === null && w.from === last ? CURVE + Math.max(w.wide + 8, w.need + 14) : 0);
  const xs = [];
  const place = () => {
    let x = START + (project ? Math.ceil(measure(project, NAME)) + 20 : 0);
    for (let i = 0; i < n; i += 1) {
      xs[i] = x;
      x += gap[i];
    }
    xs[n] = x; // where "Now" is
  };
  for (const w of W) if (w.to !== null) { // room for its parts between the two bends
    place();
    const short = 2 * CURVE + w.need - (xs[w.to] - xs[w.from]);
    if (short > 0) gap[w.to - 1] += short;
  }
  const spot = (w) => {
    const x0 = xs[w.from], x1 = w.to !== null ? xs[w.to] : w.rests ? Math.min(xs[n], x0 + CURVE + Math.max(w.wide, w.need + 14)) : xs[n];
    return { x0, x1, a: x0 + CURVE, b: w.to !== null ? x1 - CURVE : x1, l0: x0 + CURVE + 4, l1: x0 + CURVE + 4 + w.wide };
  };
  const apart = (a0, a1, b0, b1, room = 0) => a1 + room <= b0 || b1 + room <= a0;
  // How far a bend of `o`, further out, reaches into the name of `p`, nearer the project: 0 when it's clear of it
  const into = (o, p) => {
    let deep = 0;
    if (!apart(o.x0, o.a, p.l0 - 4, p.l1 + 6)) deep = Math.max(deep, Infinity); // where it leaves can't be moved by widening here
    if (o.to !== null && !apart(o.b, o.x1, p.l0 - 4, p.l1 + 6)) deep = Math.max(deep, p.l1 + 6 - o.b);
    return deep;
  };
  let done = [];
  const order = [...W].sort((p, q) => q.from - p.from || (p.to ?? n) - (q.to ?? n) || p.i - q.i);
  for (let round = 0; round <= W.length * W.length + 1; round += 1) {
    place();
    done = [];
    let more = null; // [which gap, by how much]
    for (const w of order) {
      const c = { ...w, ...spot(w) }, deepest = Math.max(0, ...done.map((d) => Math.abs(d.lane))) + 1;
      let best = null, least = null;
      for (let lane = 1; lane <= deepest; lane += 1) for (const side of [-1, 1]) {
        let cost = lane * 2 + (side === -1 ? 0 : 0.5), deep = 0;
        for (const d of done) {
          if (Math.sign(d.lane) !== side) continue;
          const far = Math.abs(d.lane);
          if (far === lane) {
            if (!apart(c.x0, c.x1, d.x0, d.x1) || !apart(c.l0, c.l1, d.l0, d.l1, 14)) deep = Infinity;
          } else {
            const [o, p] = far > lane ? [d, c] : [c, d];
            deep = Math.max(deep, into(o, p));
            for (const [q0, q1] of [[o.x0, o.a], ...(o.to !== null ? [[o.b, o.x1]] : [])]) if (!apart(q0, q1, p.x0 + 1, p.x1 - 1)) cost += 3;
          }
          if (deep === Infinity) break;
        }
        if (!deep && (!best || cost < best.cost)) best = { lane: lane * side, cost };
        if (deep && deep < Infinity && (!least || deep < least.deep)) least = { deep, lane: lane * side };
      }
      if (!best) {
        // Only an end of a line further out can be in the way here: it's moved clear of the name.
        const side = Math.sign(least.lane), lane = Math.abs(least.lane);
        for (const d of done) {
          if (Math.sign(d.lane) !== side || Math.abs(d.lane) === lane) continue;
          const [o, p] = Math.abs(d.lane) > lane ? [d, c] : [c, d], deep = into(o, p);
          if (deep > 0 && (!more || deep > more[1])) more = [o.to - 1, deep];
        }
        break;
      }
      done.push({ ...c, lane: best.lane });
    }
    if (!more) break;
    gap[more[0]] += Math.ceil(more[1]) + 1;
  }
  const spare = width - 64 - xs[n];
  if (spare > 0) { // a wide window: everything moves apart evenly, which can only make more room between a name and what's after it
    const by = spare / gap.reduce((a, b) => a + b, 0);
    for (let i = 0; i < n; i += 1) gap[i] *= 1 + by;
    place();
    for (const d of done) Object.assign(d, spot(d));
  }
  const up = Math.max(1, ...done.map((d) => -d.lane)), down = Math.max(1, ...done.map((d) => d.lane));
  const my = up * LANE + 60, high = my + down * LANE + 64;
  const right = Math.max(xs[n] + 64, ...done.map((d) => d.l1 + 14));
  return { width: Math.ceil(right), height: high, my, now: xs[n], xs: xs.slice(0, n), lines: done.sort((p, q) => p.i - q.i).map((d) => ({ ...d, y: my + d.lane * LANE })) };
}

// The line itself: out of the project, along, and back into it if it came in.
export function path(d, my) {
  const k = CURVE, way = `M${d.x0} ${my}C${d.x0 + k * 0.7} ${my} ${d.x0 + k * 0.3} ${d.y} ${d.a} ${d.y}L${d.b} ${d.y}`;
  return d.to === null ? way : `${way}C${d.b + k * 0.7} ${d.y} ${d.b + k * 0.3} ${my} ${d.x1} ${my}`;
}

// One dot for each finished part, along the line.
export function dots(d) {
  const n = d.parts.length, from = d.a + 12, to = d.b - (d.to === null ? 22 : 6);
  return d.parts.map((title, i) => ({ title, x: n > 1 ? from + ((to - from) * i) / (n - 1) : from, y: d.y }));
}
