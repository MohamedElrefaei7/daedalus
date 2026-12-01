// The page's own logic (commit 14a): the token handoff and slash-command completion. Run by tests/web/test_js.py
// with `node --test`, only when Node is already installed.
import { test } from "node:test";
import assert from "node:assert/strict";

import { KEY, takeToken } from "../../../src/daedalus/web/static/token.js";
import { commonPrefix, complete, matches } from "../../../src/daedalus/web/static/complete.js";

function fakes(hash) {
  const store = new Map();
  const replaced = [];
  return {
    loc: { hash, pathname: "/", search: "" },
    storage: { setItem: (k, v) => store.set(k, v), getItem: (k) => store.get(k) ?? null },
    history: { replaceState: (_s, _t, url) => replaced.push(url) },
    store, replaced,
  };
}

const TOKEN = "a".repeat(20) + "_-" + "Z".repeat(21);

test("the token moves from the fragment to sessionStorage and the URL is cleared", () => {
  const f = fakes("#t=" + TOKEN);
  assert.equal(takeToken(f.loc, f.storage, f.history), TOKEN);
  assert.equal(f.store.get(KEY), TOKEN);
  assert.deepEqual(f.replaced, ["/"]);
});

test("without a fragment the tab's stored token is used, and the URL is left alone", () => {
  const f = fakes("");
  f.store.set(KEY, TOKEN);
  assert.equal(takeToken(f.loc, f.storage, f.history), TOKEN);
  assert.deepEqual(f.replaced, []);
});

test("a malformed fragment is not a token", () => {
  for (const hash of ["#t=", "#t=short", "#t=" + TOKEN + "<x>", "#x=" + TOKEN]) {
    const f = fakes(hash);
    assert.equal(takeToken(f.loc, f.storage, f.history), null, hash);
    assert.deepEqual(f.replaced, []);
  }
});

const COMMANDS = ["/code", "/context", "/cost", "/diff", "/plans", "/pull"];

test("completion matches command names only, before any argument", () => {
  assert.deepEqual(matches("/co", COMMANDS), ["/code", "/context", "/cost"]);
  assert.deepEqual(matches("/co x", COMMANDS), []);
  assert.deepEqual(matches("co", COMMANDS), []);
});

test("Tab completes one match with a space, and several to their common prefix", () => {
  assert.equal(complete("/di", COMMANDS), "/diff ");
  assert.equal(complete("/p", COMMANDS), "/p");
  assert.equal(complete("/pl", COMMANDS), "/plans ");
  assert.equal(complete("/cont", COMMANDS), "/context ");
  assert.equal(complete("/c", COMMANDS), "/co");
  assert.equal(complete("/zzz", COMMANDS), "/zzz");
  assert.equal(commonPrefix(["/code", "/cost"]), "/co");
});
