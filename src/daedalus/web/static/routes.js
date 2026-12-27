// The way each line takes round the agents (commit 22f). Pure: no DOM, and the clock is passed in. Ported from
// docs/design/ten-agents-prototype.html.
//
// ★ No line passes through another agent or its arrows. Each agent, with its arrows at full size and a small margin, is a circle
// no line may enter. With nothing in the way a line is one plain curve that leaves along its arrow. With an agent in the way it
// tries each side of it, takes the shortest way counting a crossing with another line as extra length, is pulled tight, and is
// then let bend like a springy wire, so it curves only where it must.
//
// ★ A way is worked out when a line appears, and its shape when an arrow's resting place changes: never on every frame. The
// work is cut into small steps, and one frame does LIMIT_MS of them at most.
export const BIG = 1.4; // the orchestrator, against the other agents
export const REACH = 58; // from an agent's middle past its arrows at full size
export const MARGIN = 9; // px
export const LANE = 40; // px free between two full-size agents' circles, so lines pass between them and can turn there
export const STEPS = 33; // the points of a line
export const LIMIT_MS = 4;
const EASE_S = 0.55; // from the old curve to the new one
const NEAR = 11; // px short of its file
const STRAIGHT = 22; // degrees: a line that turns more than this between two of its points bends on
const ROUNDS = 4000; // at most
const SHARP = 28; // degrees: a line still this sharp may use the margins
const LEAN = (4 * Math.PI) / 180;
const STUB = 3; // px: a line shorter than this is only a stub along its arrow
const PULL = [0.012, 0.0015]; // how hard it's pulled straight: less for one that has to turn a lot, so the turn is spread out
const SIDES = 4; // agents in the way that are tried on both sides: 16 ways at most

export const dist = (p, q) => Math.hypot(p[0] - q[0], p[1] - q[1]);
const turn = (p, q, r) => (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0]);
export const cross = (a, b, c, d) => turn(a, b, c) * turn(a, b, d) < 0 && turn(c, d, a) * turn(c, d, b) < 0;
const finish = (steps) => { for (;;) { const s = steps.next(); if (s.done) return s.value; } };

// How big the agents are drawn: the biggest at which a line still fits between every two of them. `spots`: [[x, y, size]].
export function zoom(spots, most) {
  let k = most;
  for (let i = 0; i < spots.length; i += 1) {
    for (let j = i + 1; j < spots.length; j += 1) {
      k = Math.min(k, (dist(spots[i], spots[j]) - 2 * MARGIN) / (REACH * (spots[i][2] + spots[j][2]) + LANE));
    }
  }
  return Math.max(0.3, k);
}
export const circle = (at, scale) => ({ c: at, r: REACH * scale + MARGIN });

// The circles in this line's world, `give` px smaller. ★ A file inside an agent's circle can still be reached: the circle
// shrinks for it alone, and gives more, so the line needn't hook round to it.
export const around = (S, E, circles, give = 0) => circles.map((o) => ({ c: o.c, r: Math.min(o.r - give, dist(S, o.c) - 2, dist(E, o.c) - 2 - 1.5 * give) }))
  .filter((o) => o.r > 4);

// The same line as `n` points, evenly far apart.
export function spaced(L, n = STEPS) {
  const far = [0];
  for (let i = 1; i < L.length; i += 1) far.push(far[i - 1] + dist(L[i], L[i - 1]));
  const whole = far[far.length - 1] || 1;
  const out = [];
  for (let k = 0, i = 1; k < n; k += 1) {
    const t = (whole * k) / (n - 1);
    while (i < L.length - 1 && far[i] < t) i += 1;
    const f = Math.min(1, (t - far[i - 1]) / (far[i] - far[i - 1] || 1));
    out.push([0, 1].map((d) => L[i - 1][d] + (L[i][d] - L[i - 1][d]) * f));
  }
  return out;
}

const EDGE = 6; // px a line keeps from the edge of the stage
const push = (q, O, size) => { // onto the stage, and out of every circle
  if (size) {
    q[0] = Math.max(EDGE, Math.min(size[0] - EDGE, q[0]));
    q[1] = Math.max(EDGE, Math.min(size[1] - EDGE, q[1]));
  }
  for (let k = 0; k < O.length; k += 1) { // the innermost loop of all: nothing here makes an array
    const { c, r } = O[k];
    const x = q[0] - c[0];
    const y = q[1] - c[1];
    if (x >= r || -x >= r || y >= r || -y >= r) continue; // it can't be inside, so there's no root to take
    const d = Math.hypot(x, y) || 1;
    if (d < r) {
      q[0] = c[0] + (x / d) * r;
      q[1] = c[1] + (y / d) * r;
    }
  }
};

// Pulled tight round the circles; then, if it's `springy`, let bend like a wire that keeps its ends' directions `u` and `w`.
// It yields now and then, so that a caller can stop for this frame.
export function* tighten(L, O, u, w, springy = true, size = null) {
  let p = spaced(L);
  const n = p.length;
  const along = (i, from, dir, h) => { p[i] = [from[0] + dir[0] * h, from[1] + dir[1] * h]; };
  const hold = () => {
    const h = Math.min(26, dist(p[0], p[n - 1]) / 5);
    if (u) { along(1, p[0], u, h / 2); along(2, p[0], u, h); }
    if (w) { along(n - 2, p[n - 1], w, h / 2); along(n - 3, p[n - 1], w, h); }
  };
  for (let round = 0; round < 90; round += 1) {
    if (round % 30 === 29) p = spaced(p);
    for (let i = 1; i < n - 1; i += 1) {
      const [a, c, b] = [p[i - 1], p[i], p[i + 1]];
      p[i] = [c[0] + ((a[0] + b[0]) / 2 - c[0]) * 0.7, c[1] + ((a[1] + b[1]) / 2 - c[1]) * 0.7];
      push(p[i], O, size);
    }
    hold();
    if (round % 30 === 29) yield;
  }
  if (!springy) return p;
  const h = Math.min(26, Math.max(6, span(p) / (n - 1)));
  if (u) along(1, p[0], u, h);
  if (w) along(n - 2, p[n - 1], w, h);
  const first = u ? 2 : 1;
  const last = w ? n - 3 : n - 2;
  for (let round = 0; round < ROUNDS; round += 1) {
    if (round >= 260 && round % 40 === 20 && bend(spaced(p)) < STRAIGHT) break;
    const pull = PULL[round < 260 ? 0 : 1];
    const q = p;
    const past = (end, k) => [2 * end[0] - q[k][0], 2 * end[1] - q[k][1]]; // the point beyond an end mirrors the one before it
    p = q.slice();
    for (let i = first; i <= last; i += 1) {
      const a = i < 2 ? past(q[0], 2 - i) : q[i - 2];
      const b = q[i - 1];
      const c = q[i];
      const e = q[i + 1];
      const f = i > n - 3 ? past(q[n - 1], 2 * n - 4 - i) : q[i + 2];
      p[i] = [c[0] + 0.055 * (-a[0] + 4 * b[0] - 6 * c[0] + 4 * e[0] - f[0]) + pull * (b[0] + e[0] - 2 * c[0]),
        c[1] + 0.055 * (-a[1] + 4 * b[1] - 6 * c[1] + 4 * e[1] - f[1]) + pull * (b[1] + e[1] - 2 * c[1])];
      push(p[i], O, size);
    }
    if (round % 40 === 39) yield;
  }
  return p;
}
export const tight = (...how) => finish(tighten(...how));

export const span = (L) => L.reduce((t, p, i) => (i ? t + dist(p, L[i - 1]) : 0), 0);
function offLine(p, a, b) { // how far p is from the straight piece a to b
  const far = dist(a, b) ** 2 || 1;
  const t = Math.max(0, Math.min(1, ((p[0] - a[0]) * (b[0] - a[0]) + (p[1] - a[1]) * (b[1] - a[1])) / far));
  return dist(p, [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]);
}
// The sharpest turn between two neighbouring points, in degrees.
export function bend(L) {
  let most = 0;
  for (let i = 1; i < L.length - 1; i += 1) most = Math.max(most, corner(L[i - 1], L[i], L[i + 1]));
  return most;
}
function corner(p, q, r) {
  const ax = q[0] - p[0];
  const ay = q[1] - p[1];
  const bx = r[0] - q[0];
  const by = r[1] - q[1];
  return (Math.abs(Math.atan2(ax * by - ay * bx, ax * bx + ay * by)) * 180) / Math.PI;
}
export function meets(A, B) {
  let n = 0;
  for (let i = 0; i + 4 < A.length; i += 4) for (let j = 0; j + 4 < B.length; j += 4) if (cross(A[i], A[i + 4], B[j], B[j + 4])) n += 1;
  return n;
}

// Which of `circles` a straight line would go through, in order.
export function inWay(S, E, circles) {
  const [dx, dy] = [E[0] - S[0], E[1] - S[1]];
  const far = Math.hypot(dx, dy) || 1;
  return circles.map((o) => ({ o, t: ((o.c[0] - S[0]) * dx + (o.c[1] - S[1]) * dy) / (far * far),
    off: Math.abs((o.c[0] - S[0]) * dy - (o.c[1] - S[1]) * dx) / far }))
    .filter((h) => h.t > 0 && h.t < 1 && h.off < h.o.r).sort((a, b) => a.t - b.t).map((h) => h.o);
}

// ★ The way from S to E: each side of each agent in the way is tried, and the shortest wins, a crossing with one of `lines`
// counting as 55 px more. `size`: the stage's.
export function* bestWay(S, E, circles, lines, size) {
  const O = around(S, E, circles);
  const hit = inWay(S, E, O).slice(0, SIDES);
  if (!hit.length) return spaced([S, E]);
  const far = dist(S, E) || 1;
  const [nx, ny] = [-(E[1] - S[1]) / far, (E[0] - S[0]) / far];
  let win = null;
  let low = Infinity;
  for (let sides = 0; sides < 1 << hit.length; sides += 1) {
    const via = hit.map((o, i) => { const s = ((sides >> i) & 1 ? 1 : -1) * (o.r + 6); return [o.c[0] + nx * s, o.c[1] + ny * s]; });
    const L = yield* tighten([S, ...via, E], O, null, null, false);
    let cost = span(L);
    for (const o of O) if (L.some((p) => dist(p, o.c) < o.r * 0.85)) cost += 600;
    if (L.some((p) => p.some((v, d) => v < EDGE || v > size[d] - EDGE))) cost += 300;
    for (const other of lines) cost += 55 * meets(L, other);
    if (cost < low) [low, win] = [cost, L];
    yield;
  }
  return win;
}
export const best = (...how) => finish(bestWay(...how));

// One plain curve: it leaves along `s.u`, and arrives against `e.u` if that end is an arrow too.
export function arc(s, e) {
  const c = dist(s.p, e.p) * 0.4;
  const lean = (end) => [0, 1].map((d) => end.p[d] + end.u[d] * c);
  const B = lean(s);
  const [Q, C] = e.u ? [B, lean(e)] : [[0, 1].map((d) => (s.p[d] + 2 * B[d]) / 3), [0, 1].map((d) => (2 * B[d] + e.p[d]) / 3)];
  return Array.from({ length: STEPS }, (_, i) => {
    const t = i / (STEPS - 1);
    const m = 1 - t;
    return [0, 1].map((d) => m * m * m * s.p[d] + 3 * m * m * t * Q[d] + 3 * m * t * t * C[d] + t * t * t * e.p[d]);
  });
}

// Whether two lines between the same ends pass `at` on the same side: it isn't in the space between them.
export function sameSide(A, B, at) {
  const ring = [...A, ...[...B].reverse()];
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i, i += 1) {
    const [[x, y], [X, Y]] = [ring[i], ring[j]];
    if ((y > at[1]) !== (Y > at[1]) && at[0] < ((X - x) * (at[1] - y)) / (Y - y) + x) inside = !inside;
  }
  return !inside;
}

// The line sets off the way its arrow points: no more than LEAN away from it.
function aligned(L, s, e) {
  const n = L.length - 1;
  const on = (end, p) => {
    const [x, y] = [p[0] - end.p[0], p[1] - end.p[1]];
    const off = Math.atan2(end.u[0] * y - end.u[1] * x, end.u[0] * x + end.u[1] * y);
    if (Math.abs(off) <= LEAN) return p;
    const [c, s] = [Math.cos(Math.sign(off) * LEAN), Math.sin(Math.sign(off) * LEAN)];
    const far = Math.hypot(x, y);
    return [end.p[0] + (end.u[0] * c - end.u[1] * s) * far, end.p[1] + (end.u[0] * s + end.u[1] * c) * far];
  };
  return L.map((p, i) => (i === 1 ? on(s, p) : i === n - 1 && e.u ? on(e, p) : p));
}

// Where it still turns sharply, that point gives part of the turn to its neighbours.
function* soften(L, s, e, O, size) {
  let p = L;
  for (let round = 0; round < 150 && bend(p) > STRAIGHT; round += 1) {
    if (round % 10 === 9) yield;
    const q = p.map((c) => [...c]);
    for (let i = 1; i < p.length - 1; i += 1) {
      if (corner(p[i - 1], p[i], p[i + 1]) < STRAIGHT) continue;
      for (const d of [0, 1]) {
        const off = (p[i - 1][d] + p[i + 1][d]) / 2 - p[i][d];
        q[i][d] += off * 0.2;
        if (i > 1) q[i - 1][d] -= off * 0.1;
        if (i < p.length - 2) q[i + 1][d] -= off * 0.1;
      }
    }
    for (let i = 1; i < p.length - 1; i += 1) push(q[i], O, size);
    p = q;
    p = aligned(p, s, e);
  }
  return bend(p) < bend(L) ? p : L;
}

// ★ The line between two resting ends, {p, u}, along the way it was given. A file has no `u`, and the line stops just short of it.
// Where it has to turn sharply in a narrow place it may use the margins of the circles, but never what's inside them.
export function* shape(s, e, way, circles, own, size = null) {
  if (!e.u && offLine(e.p, own[0]?.c || s.p, s.p) < NEAR + STUB) return spaced([s.p, [0, 1].map((d) => s.p[d] + s.u[d] * 8)]); // the arrow is at its file
  let win = null;
  for (const give of [0, 3.5, 6.5]) { // of MARGIN, whose rest is for the straight pieces between two points
    const L = yield* soften(yield* shaped(s, e, way, circles, own, give, size), s, e, around(s.p, e.p, circles, give), size);
    if (!win || bend(L) < bend(win)) win = L;
    if (bend(win) < SHARP) break;
  }
  return win;
}
function* shaped(s, e, way, circles, own, give, size) {
  const O = around(s.p, e.p, circles, give);
  let L = arc(s, e);
  const mid = way.filter((p) => own.every((o) => dist(p, o.c) > o.r + 4));
  // ★ A line keeps its side: a plain curve that would pass an agent on the other side from its way isn't taken.
  const out = size && L.slice(1, -1).some((p) => p.some((v, d) => v < EDGE || v > size[d] - EDGE));
  if (out || L.some((p) => O.some((o) => dist(p, o.c) < o.r - 3)) || !O.every((o) => sameSide(L, [s.p, ...mid, e.p], o.c))) {
    L = yield* tighten([s.p, ...mid, e.p], O, s.u, e.u, true, size);
  }
  if (e.u) return aligned(L, s, e);
  const last = L.findLastIndex((p) => dist(p, e.p) > NEAR);
  if (last < 0) return aligned(L, s, e);
  const [p, q] = [L[last], L[Math.min(last + 1, L.length - 1)]];
  const f = Math.max(0, Math.min(1, (dist(p, e.p) - NEAR) / (dist(p, q) || 1)));
  return aligned(spaced([...L.slice(0, last + 1), [0, 1].map((d) => p[d] + (q[d] - p[d]) * f)]), s, e);
}

// The direction a way sets off in from the agent it starts at, in degrees: where that agent's arrow points.
export function leave(way, own) {
  const p = way.find((q) => dist(q, own.c) > own.r) || way[way.length - 1];
  return (Math.atan2(p[1] - own.c[1], p[0] - own.c[0]) * 180) / Math.PI;
}

export function path(L) {
  const at = (x, y) => `${Math.round(x * 100) / 100} ${Math.round(y * 100) / 100}`; // toFixed was a fifth of a frame's work
  let d = `M${at(L[0][0], L[0][1])}`;
  for (let i = 1; i < L.length - 1; i += 1) {
    const [x, y] = L[i];
    const [X, Y] = L[i + 1];
    d += `Q${at(x, y)} ${at((x + X) / 2, (y + Y) / 2)}`;
  }
  return `${d}L${at(L[L.length - 1][0], L[L.length - 1][1])}`;
}

// Every line's way and shape, and the work still to do.
export function createRouter(now = () => performance.now()) {
  let world = { sig: "", size: [0, 0], agents: new Map(), all: [] };
  const lines = new Map(); // key -> {a, b, end, way, id, goal, from, now, mix}
  const links = new Map(); // the faint ones: key -> its points
  let jobs = []; // {rank, key, steps, done}
  const ends = (w) => [world.agents.get(w.a).c, w.b ? world.agents.get(w.b).c : w.end];
  const add = (rank, key, steps, done) => {
    jobs = jobs.filter((j) => j.rank !== rank || j.key !== key);
    jobs.push({ rank, key, steps, done });
    jobs.sort((p, q) => p.rank - q.rank); // stable: first come, first served
  };
  const router = {
    worked: 0, // how many ways and shapes were worked out
    spent: 0, // ms, in the last frame's turn
    // The stage as it will rest: `agents` is slug -> {c, r}. Everything is worked out again if it changed, and only then.
    setWorld(size, agents) {
      const sig = JSON.stringify([size, [...agents].map(([k, o]) => [k, ...o.c.map(Math.round), Math.round(o.r)])]);
      if (sig === world.sig) return false;
      world = { sig, size, agents, all: [...agents.values()] };
      lines.clear();
      links.clear();
      jobs = [];
      return true;
    },
    // `wires`: key -> {a, b?, end?}. ★ A line that's still there keeps its way, whatever the others do.
    setLines(wires) {
      for (const key of [...lines.keys()]) if (!wires.has(key)) lines.delete(key);
      jobs = jobs.filter((j) => j.rank === 2 || lines.has(j.key));
      for (const [key, w] of wires) {
        if (lines.has(key) && String(lines.get(key).end || "") === String(w.end || "")) continue;
        const line = { a: w.a, b: w.b || null, end: w.b ? null : w.end, way: null, id: "", goal: null, from: null, now: null, mix: 1 };
        lines.set(key, line);
        add(0, key, (function* first() { // the others' ways as they are when its turn comes
          const others = [...lines.values()].filter((o) => o.way && ![o.a, o.b].some((x) => x === line.a || (x && x === line.b))).map((o) => o.way);
          const rest = [...world.agents].filter(([slug]) => slug !== line.a && slug !== line.b).map(([, o]) => o);
          return yield* bestWay(...ends(line), rest, others, world.size);
        }()), (way) => { line.way = way; });
      }
    },
    setLinks(list) { // [key, from, to]
      const wanted = new Set(list.map(([key]) => key));
      for (const key of [...links.keys()]) if (!wanted.has(key)) links.delete(key);
      for (const [key, S, E] of list) {
        const at = `${S}~${E}`;
        if (links.get(key)?.ends === at) continue;
        const link = { ends: at, L: null };
        links.set(key, link);
        add(2, key, bestLink(S, E), (L) => { link.L = L; });
      }
    },
    link: (key) => links.get(key)?.L || null,
    ready: (keys) => keys.every((k) => lines.get(k)?.way),
    leave(key, slug) {
      const line = lines.get(key);
      return leave(line.a === slug ? line.way : [...line.way].reverse(), world.agents.get(slug));
    },
    // ★ Where the line's ends rest. Nothing is worked out if that's where they were.
    rest(key, s, e) {
      const line = lines.get(key);
      const id = [...s.p, ...e.p, ...s.u, ...(e.u || [])].map((v) => v.toFixed(1)).join();
      if (!line?.way || id === line.id) return;
      line.id = id;
      const own = [line.a, line.b].filter(Boolean).map((slug) => world.agents.get(slug));
      add(1, key, shape(s, e, line.way, world.all, own, world.size), (L) => {
        Object.assign(line, { from: line.now, goal: L, mix: line.now ? 0 : 1 });
      });
    },
    // ★ One frame's share of the work. True if anything was finished.
    work(limit = LIMIT_MS) {
      const start = now();
      let any = false;
      router.spent = 0;
      while (jobs.length && router.spent < limit) {
        const job = jobs[0];
        const step = job.steps.next();
        if (step.done) {
          jobs.shift();
          job.done(step.value);
          router.worked += job.rank < 2 ? 1 : 0;
          any = true;
        }
        router.spent = now() - start;
      }
      return any;
    },
    // The line as it is now, easing from its old shape to its new one; null before its first.
    line(key, dt = 0, still = false) {
      const w = lines.get(key);
      if (!w?.goal) return null;
      w.mix = still ? 1 : Math.min(1, w.mix + dt / EASE_S);
      const t = w.mix ** 3 * (w.mix * (6 * w.mix - 15) + 10);
      w.now = w.mix >= 1 ? w.goal : w.goal.map((p, i) => [0, 1].map((d) => w.from[i][d] + (p[d] - w.from[i][d]) * t));
      return w.now;
    },
    settled: (key) => !!lines.get(key)?.goal && lines.get(key).mix >= 1 && !jobs.some((j) => j.key === key),
    waiting: () => jobs.length,
  };
  function* bestLink(S, E) {
    const way = yield* bestWay(S, E, world.all, [], world.size);
    const O = around(S, E, world.all);
    return inWay(S, E, O).length ? yield* tighten(way, O, null, null) : [S, E];
  }
  return router;
}
