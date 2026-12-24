// How an agent's arrows turn (commit 17b). Break 1's target. Run by tests/web/test_js.py.
import { test } from "node:test";
import assert from "node:assert/strict";

import { NEST_PUSH, near, turn } from "../../../src/daedalus/web/static/turn.js";

// Where each arrow points, 0 to 360.
const facing = (rot) => [rot[0] - 45, rot[1] + 135].map((a) => ((a % 360) + 360) % 360);
const apart = (a, b) => Math.abs(near(a, b) - a);
const turned = (from, to) => Math.abs(to[0] - from[0]) + Math.abs(to[1] - from[1]);

test("one action: the nearer arrow turns to it, at most a quarter turn, and the other sits directly across", () => {
  for (let angle = -180; angle < 180; angle += 7) {
    const t = turn([0, 0], [angle]);
    const f = facing(t.rot);
    const i = t.arrow[0];
    assert.ok(apart(f[i], angle) < 1e-9, `arrow ${i} faces ${angle}`);
    assert.ok(apart(f[1 - i], angle + 180) < 1e-9, "the other is directly across");
    assert.ok(Math.abs(t.rot[i]) <= 90 + 1e-9, `at most a quarter turn, not ${t.rot[i]}`);
    assert.deepEqual(t.push, [0, 0]);
  }
  assert.equal(turn([0, 0], [-45]).arrow[0], 0);
  assert.equal(turn([0, 0], [135]).arrow[0], 1);
});

test("two actions: each arrow faces its own, paired for the least turning", () => {
  for (let a = -180; a < 180; a += 31) {
    for (let b = -180; b < 180; b += 37) {
      const from = [20, -65];
      const t = turn(from, [a, b]);
      const f = facing(t.rot);
      assert.ok(apart(f[t.arrow[0]], a) < 1e-9 && apart(f[t.arrow[1]], b) < 1e-9);
      assert.notEqual(t.arrow[0], t.arrow[1]);
      const now = facing(from);
      const other = apart(now[1 - t.arrow[0]], a) + apart(now[t.arrow[0]], b);
      assert.ok(turned(from, t.rot) <= other + 1e-9, "the other pairing turns less");
    }
  }
});

test("targets under 75 degrees apart: the second arrow slides outward, so they nest", () => {
  const close = turn([0, 0], [0, 40]);
  assert.equal(close.push[close.arrow[1]], NEST_PUSH);
  assert.equal(close.push[close.arrow[0]], 0);
  assert.deepEqual(turn([0, 0], [0, 80]).push, [0, 0]);
  assert.notDeepEqual(turn([0, 0], [170, -170]).push, [0, 0], "20 degrees apart, across the wrap");
});

test("idle: the arrows settle opposite each other", () => {
  const busy = turn([0, 0], [10, 60]);
  const f = facing(turn(busy.rot, []).rot);
  assert.ok(Math.abs(apart(f[0], f[1]) - 180) < 1e-9);
  assert.equal(turn(busy.rot, []).rot[0], busy.rot[0], "the first stays where it was");
});

test("an arrow always goes the short way round", () => {
  assert.equal(near(170, -170), 190);
  assert.equal(near(-170, 170), -190);
  assert.equal(near(0, 350), -10);
  assert.equal(near(725, 0), 720);
  const t = turn([170 + 45, 170 + 45], [-170]);
  assert.ok(Math.abs(t.rot[t.arrow[0]] - 215) <= 20 + 1e-9);
});

test("an arrow already on its target stays there when a second action starts", () => {
  const one = turn([0, 0], [30]);
  const two = turn(one.rot, [30, 200]);
  assert.equal(two.arrow[0], one.arrow[0]);
  assert.ok(Math.abs(two.rot[one.arrow[0]] - one.rot[one.arrow[0]]) < 1e-9);
});
