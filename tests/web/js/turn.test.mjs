// How an agent's arrows turn, grow and make room (commit 18.0). Breaks A1 to A5. Run by tests/web/test_js.py.
import { test } from "node:test";
import assert from "node:assert/strict";

import { FULL, LEAST, MAX, SHAPE, SPIN, TOP_SPEED, aim, createArrows, ease, fit, hub, move, short, sizeOf, spread } from "../../../src/daedalus/web/static/turn.js";
import { createSlots } from "../../../src/daedalus/web/static/slots.js";

const FRAME = 1 / 60;
const run = (s, seconds, still) => { for (let t = 0; t < seconds; t += FRAME) move(s, FRAME, still); };
const acts = (...angles) => angles.map((angle, i) => ({ key: `k${i}`, angle }));
const gap = (a, b) => Math.abs(short(a, b));

// A repeatable random source.
function random(seed) {
  let x = seed;
  return () => {
    x = (x * 1664525 + 1013904223) % 4294967296;
    return x / 4294967296;
  };
}

// The corners of an arrow as drawn, and whether two outlines cross.
const outline = (r) => {
  const [H, z, a] = [hub(r.half), sizeOf(r.half), (r.ang * Math.PI) / 180];
  return SHAPE.split(" ").map((p) => {
    const [x, y] = p.split(",").map(Number);
    const X = H + (x - H) * z;
    return [X * Math.cos(a) - y * z * Math.sin(a), X * Math.sin(a) + y * z * Math.cos(a)];
  });
};
const side = (a, b, c) => (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]);
const crosses = (p, q) => p.some((a, i) => q.some((c, j) => {
  const b = p[(i + 1) % 4];
  const d = q[(j + 1) % 4];
  return side(a, b, c) * side(a, b, d) < 0 && side(c, d, a) * side(c, d, b) < 0;
}));

// 10,000 frames of 1 to 8 actions starting and ending, often in nearly the same direction, through the real slots.
function* frames(seed) {
  const rnd = random(seed);
  const clock = { ms: 0 };
  const slots = createSlots(() => clock.ms);
  const s = createArrows();
  const open = [];
  let n = 0;
  let crowd = 90;
  let most = 1 + Math.floor(rnd() * 8);
  for (let f = 0; f < 10000; f += 1) {
    if (rnd() < 0.005) most = Math.floor(rnd() * 9);
    if (rnd() < 0.01) crowd = rnd() * 360;
    if (open.length < most && rnd() < 0.1) {
      n += 1;
      const angle = rnd() < 0.6 ? crowd + rnd() * 10 : rnd() * 360;
      slots.start({ span: `s${n}`, angle });
      open.push(`s${n}`);
    }
    while (open.length > most || (open.length && rnd() < 0.02)) slots.end(open.splice(Math.floor(rnd() * open.length), 1)[0]);
    clock.ms += FRAME * 1000;
    slots.settle();
    const showing = slots.view();
    aim(s, showing.map((a) => ({ key: a.span, angle: a.angle })));
    const before = new Map(s.arrows.map((r) => [r, { half: r.half, ang: r.ang }]));
    move(s, FRAME);
    yield { f, s, before, showing };
  }
}

test("no two arrows overlap in any frame", () => {
  for (const { f, s } of frames(18)) {
    for (let i = 0; i < s.arrows.length; i += 1) {
      for (let j = i + 1; j < s.arrows.length; j += 1) {
        const [p, q] = [s.arrows[i], s.arrows[j]];
        if (!p.half || !q.half) continue; // no size: it isn't there yet
        assert.ok(p.half + q.half <= gap(p.ang, q.ang) + 1e-6, `frame ${f}: two arrows overlap by ${p.half + q.half - gap(p.ang, q.ang)} degrees`);
        assert.ok(!crosses(outline(p), outline(q)), `frame ${f}: two drawn arrows cross`);
      }
    }
  }
});

test("sizes change gradually: at most a quarter of full size in a frame", () => {
  let worst = 0;
  let where = 0;
  for (const seed of [7, 22, 41, 60]) {
    for (const { f, s, before } of frames(seed)) {
      for (const r of s.arrows) {
        const step = Math.abs(sizeOf(r.half) - sizeOf(before.get(r).half));
        if (step > worst) [worst, where] = [step, f];
      }
    }
  }
  assert.ok(worst <= 0.25, `frame ${where}: an arrow's size jumped by ${worst.toFixed(2)} of full size`);
});

test("arrows turn at 240 degrees a second at most", () => {
  for (const { f, s, before } of frames(99)) {
    for (const r of s.arrows) {
      const v = Math.abs(r.ang - before.get(r).ang) / FRAME;
      assert.ok(v <= TOP_SPEED + SPIN + 1e-6, `frame ${f}: ${v} degrees a second`);
    }
  }
});

test("every open action has its own arrow, up to six", () => {
  for (const { showing, s } of frames(3)) {
    assert.ok(showing.length <= MAX);
    for (const a of showing) assert.equal(s.arrows.filter((r) => r.key === a.span).length, 1);
  }
  for (let n = 0; n <= MAX; n += 1) {
    const s = createArrows();
    aim(s, acts(...Array.from({ length: n }, (_, i) => i * 13)));
    run(s, 4);
    assert.equal(s.arrows.length, Math.max(2, n), `${n} actions`);
  }
});

test("one action: a full-size arrow on it and one straight across", () => {
  const s = createArrows();
  aim(s, []);
  run(s, 1);
  aim(s, acts(200));
  run(s, 3);
  const [on, across] = [s.arrows.find((r) => r.key), s.arrows.find((r) => !r.key)];
  assert.ok(gap(on.ang, 200) < 0.1 && gap(across.ang, 20) < 0.1);
  for (const r of s.arrows) assert.ok(Math.abs(sizeOf(r.half) - 1) < 0.01, `size ${sizeOf(r.half)}`);
});

test("every arrow rests at a visible size, even with four targets within ten degrees", () => {
  const targets = [40, 43, 46, 50];
  const s = createArrows();
  aim(s, acts(...targets));
  run(s, 5);
  assert.equal(s.arrows.length, 4);
  for (const r of s.arrows) assert.ok(r.half >= LEAST - 0.1, `an arrow rests at ${r.half.toFixed(1)} degrees a side`);
  const mean = targets.reduce((a, b) => a + b) / 4;
  assert.ok(gap(s.arrows.reduce((a, r) => a + short(mean, r.ang), 0) / 4 + mean, mean) < 0.5, "nudged evenly");
  assert.deepEqual(spread([0, 90, 200]), [0, 90, 200], "with room, nothing is nudged");
});

test("crowded arrows get their fair share, and return to full size when space frees up", () => {
  assert.deepEqual(fit([0, 180]).map((h) => Math.round(h)), [49, 49]);
  const [a, b, c] = fit([0, 60, 200]);
  assert.ok(Math.abs(a - 28) < 1e-6 && Math.abs(b - 28) < 1e-6 && c === FULL, `${[a, b, c]}`);
  const s = createArrows();
  aim(s, acts(0, 30, 60, 90));
  run(s, 3);
  assert.ok(Math.max(...s.arrows.map((r) => r.half)) < 40, "crowded");
  aim(s, acts(0));
  run(s, 3);
  assert.equal(s.arrows.length, 2);
  for (const r of s.arrows) assert.ok(r.half > FULL - 0.5, `an arrow stayed small: ${r.half.toFixed(1)} of ${FULL}`);
});

test("an idle agent turns slowly, its two arrows opposite each other, after 1.2 seconds", () => {
  const s = createArrows();
  aim(s, acts(10, 40));
  run(s, 2);
  aim(s, []);
  run(s, 1.1);
  assert.equal(s.spin, 0);
  run(s, 6);
  const at = s.lead.ang;
  run(s, 10);
  const turned = s.lead.ang - at;
  assert.ok(Math.abs(turned - 97) < 1, `it turned ${turned.toFixed(1)} degrees in 10 s, not 97`);
  assert.equal(s.arrows.length, 2);
  assert.ok(Math.abs(gap(s.lead.ang, s.mate.ang) - 180) < 0.5, `${gap(s.lead.ang, s.mate.ang)}`);
  for (const r of s.arrows) assert.ok(r.half > FULL - 0.5);
});

test("with reduced motion, arrows go straight to their places and nothing turns", () => {
  const s = createArrows();
  aim(s, []);
  move(s, FRAME, true);
  const at = s.arrows.map((r) => r.ang);
  run(s, 10, true);
  assert.deepEqual(s.arrows.map((r) => r.ang), at, "an idle agent turned under reduced motion");
  aim(s, acts(100, 250));
  move(s, FRAME, true);
  assert.deepEqual(s.arrows.map((r) => Math.round(r.ang)).sort((a, b) => a - b), [100, 250]);
  for (const r of s.arrows) assert.ok(r.half > FULL - 0.5);
});

test("a new arrow with no room yet has no size until its neighbours have shrunk", () => {
  const s = createArrows();
  aim(s, acts(0, 180));
  run(s, 3);
  const old = s.arrows.find((r) => r.key === "k0");
  aim(s, acts(0, 180, 1)); // it starts right beside a full-size one
  let seen = 0;
  let was = sizeOf(old.half);
  for (let t = 0; t < 2; t += FRAME) {
    move(s, FRAME);
    assert.ok(Math.abs(sizeOf(old.half) - was) <= 0.25, `a neighbour jumped from ${was.toFixed(2)} to ${sizeOf(old.half).toFixed(2)}`);
    was = sizeOf(old.half);
    for (const r of s.arrows) if (r !== old && r.half) seen += 1;
  }
  assert.ok(seen, "it never came");
  for (const r of s.arrows) assert.ok(r.half >= LEAST - 0.5, `${r.half}`);
});

test("when two would touch, the newer arrow gives way", () => {
  const old = { ang: 0, v: 0, half: 40, age: 1, wanted: true, to: 0, key: "a" };
  const young = { ang: 30, v: 0, half: 20, age: 0, wanted: true, to: 30, key: "b" };
  ease([old, young], 0);
  assert.ok(old.half > 25 && young.half < 5, `${old.half} and ${young.half}`);
});
