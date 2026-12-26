// "2 of 5 agents carving marble" (commit 22.0). Break 6.
import { test } from "node:test";
import assert from "node:assert/strict";

import { EVERY_MS, PHRASES, another, createCount } from "../../../src/daedalus/web/static/phrases.js";

function counter(random = Math.random) {
  const at = { seen: [], heard: [], tick: null, ms: 0 };
  const c = createCount({ show: (t) => at.seen.push(t), hear: (t) => at.heard.push(t), random,
    every: (fn, ms) => { Object.assign(at, { tick: fn, ms }); return 1; }, stop: () => { at.tick = null; } });
  return { c, at, last: () => at.seen.at(-1) };
}

test("the list has the prototype's 24, extractinating among them, and never gives the same one twice in a row", () => {
  assert.ok(PHRASES.length >= 24 && PHRASES.includes("extractinating") && new Set(PHRASES).size === PHRASES.length);
  for (const r of [0, 0.5, 0.999999, 1]) for (const p of PHRASES) assert.notEqual(another(p, () => r), p);
  const { c, at, last } = counter(() => 0); // the unluckiest source there is
  c.set("1 of 3 agents", "1 of 3 agents working");
  c.start();
  let was = last();
  for (let i = 0; i < 50; i += 1) {
    c.working(true);
    at.tick();
    assert.notEqual(last(), was, "the same phrase twice in a row");
    was = last();
  }
});

test("the numbers move inside the phrase that's showing, and a screen reader hears only them", () => {
  const { c, at, last } = counter();
  c.set("0 of 3 agents", "0 of 3 agents working");
  c.start();
  const phrase = last().replace("0 of 3 agents ", "");
  assert.ok(PHRASES.includes(phrase), last());
  c.set("2 of 3 agents", "2 of 3 agents working");
  assert.equal(last(), `2 of 3 agents ${phrase}`);
  c.set("2 of 3 agents", "2 of 3 agents working");
  assert.deepEqual(at.heard, ["0 of 3 agents working", "2 of 3 agents working"], "once for each change, and no phrase");
});

test("a new one comes when a run starts and every 20 seconds until nothing runs", () => {
  const { c, at, last } = counter();
  c.set("0 of 3 agents", "0 of 3 agents working");
  const idle = last();
  assert.equal(at.tick, null, "nothing runs, nothing changes");
  c.start();
  assert.ok(last() !== idle && at.ms === EVERY_MS && EVERY_MS === 20000);
  c.working(true);
  const n = at.seen.length;
  c.working(true); // the next agent's step isn't a new run
  assert.equal(at.seen.length, n);
  c.working(false);
  at.tick();
  assert.deepEqual([at.tick, at.seen.length], [null, n]);
});
