import test from "node:test";
import assert from "node:assert/strict";
import { HEADER, createApi } from "../../../src/daedalus/web/static/api.js";

const answer = (of, body, ok = true) => ({ ok, status: ok ? 200 : 404, json: async () => body, headers: { get: (h) => (h === HEADER ? of : null) } });
const make = (answers, project) => createApi({ fetch: async () => answers.shift(), token: () => "t", project, wait: async () => {} });

test("★ an answer about the project he left is never handed on: it's asked again", async () => {
  const api = make([answer("alpha", { x: "alpha's" }), answer("beta", { x: "beta's" })], () => "beta");
  assert.deepEqual(await api("/api/graph"), { x: "beta's" });
});

test("an error of the other project's isn't handed on either, and one of this project's is", async () => {
  const api = make([answer("alpha", { error: "alpha's" }, false), answer("beta", { error: "beta's" }, false)], () => "beta");
  await assert.rejects(api("/api/graph"), /beta's/);
});

test("a name with other letters in it is the same name", async () => {
  const api = make([answer(encodeURIComponent("café"), { x: 1 })], () => "café");
  assert.deepEqual(await api("/api/graph"), { x: 1 });
});

test("it doesn't ask for ever", async () => {
  const api = createApi({ fetch: async () => answer("alpha", {}), token: () => "t", project: () => "beta", wait: async () => {} });
  await assert.rejects(api("/api/graph"), /project changed/);
});
