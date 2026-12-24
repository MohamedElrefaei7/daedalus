// What the graph shows of the feed, and for how long (commit 17b). Breaks 2 and 3. Run by tests/web/test_js.py.
import { test } from "node:test";
import assert from "node:assert/strict";

import { createFeed } from "../../../src/daedalus/web/static/feed.js";
import { MAX } from "../../../src/daedalus/web/static/turn.js";
import { MAX_WAITING, MIN_MS, createSlots } from "../../../src/daedalus/web/static/slots.js";

function clock() {
  const c = () => c.now;
  c.now = 0;
  return c;
}
const ev = (n, phase, more = {}) => ({ id: n, span: `s${n}`, phase, agent: "coder", kind: "read", target_kind: "file", target: `f${n}.py`, ...more });
const msg = (events, more = {}) => ({ snapshot: false, events, open: [], said: 0, ...more });
const shown = (slots) => slots.view().map((a) => a.target);

test("a 5 ms read stays visible for at least 1.2 s", () => {
  const now = clock();
  const s = createSlots(now);
  s.start({ span: "a", target: "a.py" });
  now.now = 5;
  s.end("a");
  assert.deepEqual(shown(s), ["a.py"]);
  assert.equal(s.due(), MIN_MS - 5);
  now.now = 1199;
  s.settle();
  assert.deepEqual(shown(s), ["a.py"], "gone before its 1.2 s");
  now.now = 1200;
  s.settle();
  assert.deepEqual(shown(s), []);
  assert.equal(s.due(), null);
});

test("a seventh action waits for a slot: it never replaces one still showing", () => {
  const now = clock();
  const s = createSlots(now);
  const seven = [..."abcdefg"];
  for (const n of seven) {
    s.start({ span: n, target: n });
    s.end(n);
  }
  assert.deepEqual(shown(s), seven.slice(0, MAX));
  now.now = 1200;
  s.settle();
  assert.deepEqual(shown(s), ["g"]);
  now.now = 2399;
  s.settle();
  assert.deepEqual(shown(s), ["g"], "it gets its own 1.2 s, from when it was shown");
});

test("a long action keeps its slot until it ends", () => {
  const now = clock();
  const s = createSlots(now);
  s.start({ span: "a", target: "a" });
  now.now = 60000;
  s.settle();
  assert.deepEqual(shown(s), ["a"]);
  s.end("a");
  assert.deepEqual(shown(s), []);
});

test("past five waiting, the graph skips to the newest; every event still refreshes its window", () => {
  const now = clock();
  const feed = createFeed(now);
  const skipped = [];
  let refreshed = 0;
  for (let n = 1; n <= 20; n += 1) {
    for (const phase of ["start", "end"]) {
      const got = feed.apply(msg([ev(n, phase)]));
      skipped.push(...got.skipped.map((a) => a.target));
      if (got.refresh.has("coder")) refreshed += 1;
    }
  }
  assert.equal(refreshed, 40, "an event the graph skipped never reached its window");
  const waits = MAX_WAITING + 1; // the sixth to wait skips the five before it
  assert.equal(feed.of("coder").waiting(), 1 + ((20 - MAX - waits) % MAX_WAITING));
  assert.deepEqual(skipped.slice(0, 5), ["f7.py", "f8.py", "f9.py", "f10.py", "f11.py"]);
  now.now = 1200;
  feed.settle();
  assert.ok(!shown(feed.of("coder")).some((t) => skipped.includes(t)));
});

test("thinking has no arrow, a snapshot starts over, and something said refreshes the open window", () => {
  const feed = createFeed(clock());
  const got = feed.apply(msg([ev(1, "start", { kind: "say", target: null })]));
  assert.deepEqual(feed.of("coder").view(), []);
  assert.ok(got.refresh.has("coder"));
  feed.apply(msg([ev(2, "start")]));
  assert.equal(feed.apply(msg([], { said: 7 })).all, true);
  assert.equal(feed.apply(msg([], { said: 7 })).all, false);
  feed.apply(msg([], { snapshot: true, open: [ev(9, "start")], said: 7 }));
  assert.deepEqual(shown(feed.of("coder")), ["f9.py"]);
});
