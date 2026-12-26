// Which lines the graph has, and who has an arrow on each (commit 22.0). Break 7.
import { test } from "node:test";
import assert from "node:assert/strict";

import { connect, pair } from "../../../src/daedalus/web/static/wires.js";
import { MAX } from "../../../src/daedalus/web/static/turn.js";

const ask = (key, agent) => ({ key, colour: "ask", agent });
const read = (key) => ({ key, colour: "read", end: [0, 0] });
const keys = (list) => list.map((a) => a.key);

test("when one agent asks another, both have an arrow on the one line between them", () => {
  const { arrows, wires } = connect(new Map([["tests", [ask("s1", "backend")]], ["backend", [read("s2")]], ["docs", []]]));
  assert.deepEqual(keys(arrows.get("tests")), ["agent backend"]);
  assert.deepEqual(keys(arrows.get("backend")), ["agent tests", "s2"], "the asked agent has no arrow back at the asker");
  assert.deepEqual(arrows.get("docs"), []);
  assert.deepEqual([...wires.keys()].sort(), [pair("tests", "backend"), "backend>s2"].sort());
  const w = wires.get(pair("tests", "backend"));
  assert.deepEqual([w.a, w.aKey, w.b, w.bKey], ["backend", "agent tests", "tests", "agent backend"], "from tip to tip");
});

test("the arrow back is there for exactly as long as the question is open", () => {
  const open = connect(new Map([["tests", [ask("s1", "backend")]], ["backend", []]]));
  assert.equal(open.arrows.get("backend").length, 1);
  const done = connect(new Map([["tests", []], ["backend", []]]));
  assert.deepEqual([done.arrows.get("backend"), done.wires.size], [[], 0]);
});

test("two agents that ask each other at once have one line", () => {
  const { arrows, wires } = connect(new Map([["a", [ask("s1", "b")]], ["b", [ask("s2", "a")]]]));
  assert.equal(wires.size, 1, "two lines between the same two agents");
  assert.deepEqual([keys(arrows.get("a")), keys(arrows.get("b"))], [["agent b"], ["agent a"]]);
});

test("asking and then waiting for the answer is one arrow, and one agent never has more than six", () => {
  const own = new Map([["a", [ask("s1", "o"), ask("s2", "o")]], ["o", Array.from({ length: 5 }, (_, i) => read(`r${i}`))]]);
  for (const x of ["b", "c", "d"]) own.set(x, [ask(`s-${x}`, "o")]);
  const { arrows, wires } = connect(own);
  assert.deepEqual(keys(arrows.get("a")), ["agent o"]);
  assert.equal(arrows.get("o").length, MAX);
  assert.deepEqual(keys(arrows.get("o")).slice(0, 4), ["agent a", "agent b", "agent c", "agent d"], "who it's talking to comes first");
  for (const x of ["a", "b", "c", "d"]) assert.ok(wires.has(pair(x, "o")), `${x} lost its line`);
});
