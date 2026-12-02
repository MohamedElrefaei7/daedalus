// The page's own logic (commit 14a): the token handoff and slash-command completion. Run by tests/web/test_js.py
// with `node --test`, only when Node is already installed.
import { test } from "node:test";
import assert from "node:assert/strict";

import { CHANNEL, KEY, askForToken, shareToken, takeToken } from "../../../src/daedalus/web/static/token.js";
import { commonPrefix, complete, matches } from "../../../src/daedalus/web/static/complete.js";
import { controls } from "../../../src/daedalus/web/static/session.js";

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

test("a tab without the session can't type, complete, send or act (14b A1)", () => {
  for (const role of ["readonly", null, undefined]) {
    const c = controls({ role, ended: false, busy: false });
    assert.deepEqual([c.live, c.input, c.send, c.stop, c.completion, c.actions], [false, false, false, false, false, false],
      String(role));
  }
  const ended = controls({ role: "live", ended: true, busy: false });
  assert.equal(ended.input || ended.actions, false);
  const live = controls({ role: "live", ended: false, busy: false });
  assert.deepEqual([live.input, live.send, live.completion, live.actions, live.stop], [true, true, true, true, false]);
  const busy = controls({ role: "live", ended: false, busy: true });
  assert.deepEqual([busy.input, busy.send, busy.actions, busy.stop], [true, false, false, true]);
});

test("a tab opened without the token gets it from a tab already open", async () => {
  const open = new BroadcastChannel(CHANNEL);
  const fresh = new BroadcastChannel(CHANNEL);
  try {
    shareToken(open, TOKEN);
    const f = fakes("");
    assert.equal(await askForToken(fresh, f.storage, 2000), TOKEN);
    assert.equal(f.store.get(KEY), TOKEN, "kept in this tab's sessionStorage");
  } finally {
    open.close();
    fresh.close();
  }
});

test("with no tab to answer, or only a bad answer, there's no token", async () => {
  const fresh = new BroadcastChannel(CHANNEL);
  const liar = new BroadcastChannel(CHANNEL);
  try {
    const f = fakes("");
    assert.equal(await askForToken(fresh, f.storage, 100), null);
    for (const bad of [{ type: "token", token: "<script>" }, { type: "token", token: "x".repeat(10) },
      { type: "token", token: "x".repeat(44) }, { type: "token", token: TOKEN, extra: 1 }, { type: "tok", token: TOKEN },
      [TOKEN], TOKEN]) {
      liar.onmessage = () => liar.postMessage(bad);
      assert.equal(await askForToken(fresh, f.storage, 150), null, JSON.stringify(bad)); // A2: ignored, as no answer
    }
    shareToken(liar, null);
    assert.equal(await askForToken(fresh, f.storage, 100), null, "a tab without a token doesn't answer");
    assert.equal(f.store.size, 0);
  } finally {
    fresh.close();
    liar.close();
  }
});
