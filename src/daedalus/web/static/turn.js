// How an agent's arrows turn, grow and make room for each other (commit 18.0). Pure: no DOM and no clock, so
// `node --test` runs thousands of frames of it. Ported from docs/design/workspace-prototype.html. Angles are in degrees,
// screen-wise (0 is right, 90 is down).
//
// ★ One arrow per open action, up to MAX. With one action a second arrow sits straight across; with none, the two rest
// opposite each other and turn slowly. No two arrows overlap in any frame.

// An arrow points along +x. FULL is its half-width in degrees seen from the ring's centre; LEAST the smallest it rests at.
export const SHAPE = "55.4,0 18.3,-21.2 48.7,0 18.3,21.2";
export const FULL = 49.3;
export const LEAST = 18;
export const PAD = 4; // degrees between neighbours
export const MAX = 6;
export const TOP_SPEED = 240; // degrees a second
export const SPIN = 9.7; // an idle agent, degrees a second
export const QUIET_S = 1.2; // with nothing open for this long, it starts to turn
const STEP = 0.017; // seconds: a long frame is several small ones

const mod = (x) => ((x % 360) + 360) % 360;
// The signed way from one angle to another: always the short way round.
export const short = (from, to) => mod(to - from + 180) - 180;

// Crowded arrows slide a little outward, where the same angle leaves room for a bigger arrow.
export const hub = (h) => 30 + 12 * Math.min(1, Math.max(0, (FULL - h) / (FULL - LEAST)));
// The scale at which an arrow covers exactly `h` degrees on each side.
export function sizeOf(h) {
  const t = Math.tan((h * Math.PI) / 180);
  const H = hub(h);
  return (H * t) / (21.2 + (H - 18.3) * t);
}

const byAngle = (a) => a.map((_, i) => i).sort((i, j) => mod(a[i]) - mod(a[j]));

// The largest fair half-widths at these angles: every arrow grows alike until it's full or meets a neighbour.
export function fit(angles) {
  const n = angles.length;
  if (n < 2) return angles.map(() => FULL);
  const order = byAngle(angles);
  const h = angles.map(() => 0);
  const growing = angles.map(() => true);
  const gaps = order.map((i, k) => {
    const j = order[(k + 1) % n];
    const gap = mod(angles[j]) - mod(angles[i]) + (k === n - 1 ? 360 : 0);
    return [i, j, Math.max(0, gap - PAD)];
  });
  for (let round = 0; round <= 2 * n && growing.some(Boolean); round += 1) {
    let d = Infinity;
    growing.forEach((g, i) => { if (g) d = Math.min(d, FULL - h[i]); });
    for (const [i, j, gap] of gaps) {
      const both = growing[i] + growing[j];
      if (both) d = Math.min(d, (gap - h[i] - h[j]) / both);
    }
    d = Math.max(0, d);
    growing.forEach((g, i) => { if (g) h[i] += d; });
    growing.forEach((g, i) => { if (g && h[i] >= FULL - 1e-6) growing[i] = false; });
    for (const [i, j, gap] of gaps) {
      if (h[i] + h[j] >= gap - 1e-6) {
        growing[i] = false;
        growing[j] = false;
      }
    }
  }
  return h;
}

// Nudge directions apart just enough that every arrow can rest at the smallest size.
export function spread(targets) {
  const a = targets.map(mod);
  const n = a.length;
  const need = 2 * LEAST + PAD;
  for (let round = 0; round < 80 && n > 1; round += 1) {
    let hit = false;
    const order = byAngle(a);
    for (let k = 0; k < n; k += 1) {
      const i = order[k];
      const j = order[(k + 1) % n];
      const gap = a[j] - a[i] + (k === n - 1 ? 360 : 0);
      if (gap < need - 0.01) {
        a[i] -= (need - gap) / 2;
        a[j] += (need - gap) / 2;
        hit = true;
      }
    }
    for (let i = 0; i < n; i += 1) a[i] = mod(a[i]);
    if (!hit) break;
  }
  return a;
}

// Ease every width toward its fair share, then cut any pair that would touch. ★ A new arrow gives way whole: with no room
// yet it has no size, and waits, unseen, until its neighbours have shrunk. Taking the room at once would make them jump.
export function ease(arrows, dt) {
  const on = arrows.filter((r) => r.wanted);
  const now = fit(on.map((r) => r.ang));
  const then = fit(on.map((r) => r.to ?? r.ang)); // never bigger than there will be room for
  const goal = new Map(on.map((r, i) => [r, Math.min(now[i], then[i]) / (1 + (on.length > 2 ? Math.abs(r.v) / 90 : 0))]));
  for (const r of arrows) {
    const g = goal.get(r) ?? 0;
    r.half += (g - r.half) * (1 - Math.exp(-dt * (g < r.half ? 9 : 5)));
    r.age = Math.min(1, r.age + dt * 2.5);
  }
  for (let i = 0; i < arrows.length; i += 1) { // cutting one pair never makes another worse: once round is enough
    for (let j = i + 1; j < arrows.length; j += 1) {
      const p = arrows[i];
      const q = arrows[j];
      const room = Math.abs(short(p.ang, q.ang)) - PAD * Math.min(1, p.half / 9, q.half / 9);
      const over = p.half + q.half - Math.max(0, room);
      if (over <= 0) continue;
      if (p.age < 1 && p.age < q.age) p.half = Math.max(0, p.half - over);
      else if (q.age < 1 && q.age < p.age) q.half = Math.max(0, q.half - over);
      else {
        const a = (over * p.half) / (p.half + q.half);
        p.half -= a;
        q.half -= over - a;
      }
    }
  }
}

// One agent's arrows. Each: {ang, v, half, age, wanted, to: where it's turning, key: its action or null}.
export const createArrows = () => ({ arrows: [], lead: null, mate: null, spin: 0, quiet: 0, sig: null });

// Give every action its arrow. `acts`: [{key, angle}], at most MAX. Nothing happens if nothing changed.
export function aim(s, acts) {
  const sig = acts.map((a) => `${a.key}@${a.angle.toFixed(1)}`).join();
  if (sig === s.sig) return;
  s.sig = sig;
  const T = spread(acts.map((a) => a.angle));
  const left = new Set(s.arrows);
  const add = (ang) => {
    const r = { ang, v: 0, half: 0, age: 0, wanted: true, to: ang, key: null };
    s.arrows.push(r);
    return r;
  };
  const nearest = (angle) => [...left].sort((a, b) => Math.abs(short(a.ang, angle)) - Math.abs(short(b.ang, angle)))[0];
  const todo = [];
  acts.forEach((a, i) => { // an arrow keeps its action
    const r = s.arrows.find((x) => x.key === a.key && left.has(x));
    if (r) {
      left.delete(r);
      Object.assign(r, { to: T[i], wanted: true });
    } else todo.push(i);
  });
  for (const i of todo) {
    const r = nearest(T[i]) || add(T[i]);
    left.delete(r);
    Object.assign(r, { to: T[i], wanted: true, key: acts[i].key });
  }
  s.lead = null;
  s.mate = null;
  if (acts.length === 1) { // the second sits straight across
    const r = nearest(T[0] + 180) || add(T[0] + 180);
    left.delete(r);
    Object.assign(r, { to: T[0] + 180, wanted: true, key: null });
  }
  if (!acts.length) {
    const rest = [...left].sort((a, b) => b.half - a.half);
    s.lead = rest[0] || add(-45);
    s.mate = rest[1] || add(s.lead.ang + 180);
    left.delete(s.lead);
    left.delete(s.mate);
    Object.assign(s.lead, { to: null, wanted: true, key: null });
    Object.assign(s.mate, { wanted: true, key: null });
    s.quiet = 0;
  }
  for (const r of left) Object.assign(r, { wanted: false, to: r.ang, key: null });
}

// Where every action's arrow will rest, and how wide: key -> {ang, half}. Its line is drawn for that place (routes.js).
export function resting(s) {
  const on = s.arrows.filter((r) => r.wanted);
  const h = fit(on.map((r) => r.to ?? r.ang));
  return new Map(on.map((r, i) => [r.key, { ang: r.to, half: h[i] }]).filter(([key]) => key !== null));
}

function step(s, dt, still) {
  s.quiet += dt;
  const want = !still && s.lead && s.quiet > QUIET_S ? SPIN : 0;
  s.spin = still ? 0 : s.spin + (want - s.spin) * Math.min(1, dt * 1.6);
  if (still) { // prefers-reduced-motion: straight to its place, at its size
    for (const r of s.arrows) {
      if (r === s.mate && s.lead) r.to = s.lead.ang + 180;
      Object.assign(r, { ang: r === s.lead ? r.ang : r.to, v: 0, half: 0, age: 1 });
    }
    const on = s.arrows.filter((r) => r.wanted);
    const h = fit(on.map((r) => r.ang));
    on.forEach((r, i) => { r.half = h[i]; });
  } else {
    for (const r of s.arrows) {
      if (r === s.lead) {
        r.v *= Math.exp(-6 * dt);
        r.ang += (r.v + s.spin) * dt;
        continue;
      }
      if (r === s.mate) r.to = s.lead.ang + 180;
      const drift = r === s.mate ? s.spin : 0; // so it keeps straight across, not a little behind
      r.v = Math.max(-TOP_SPEED, Math.min(TOP_SPEED, r.v + (60 * short(r.ang, r.to) - 15.5 * (r.v - drift)) * dt));
      r.ang += r.v * dt;
    }
    ease(s.arrows, dt);
  }
  s.arrows = s.arrows.filter((r) => r.wanted || r.half > 0.4);
}

export function move(s, dt, still = false) {
  const n = Math.max(1, Math.ceil(dt / STEP));
  for (let i = 0; i < n; i += 1) step(s, dt / n, still);
}
