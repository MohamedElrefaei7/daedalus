// The page's start-up (commit 14c Part A): it acts on nothing in its URL but the token, never takes over by itself,
// and recovers from a bogus #t=. Run by tests/web/test_js.py with `node --test`, only when Node is installed.
import { test } from "node:test";
import assert from "node:assert/strict";

import { OLD_PAGE, createSession, whyClosed } from "../../../src/daedalus/web/static/boot.js";
import { CHANNEL, KEY, shareToken } from "../../../src/daedalus/web/static/token.js";

const TOKEN = "a".repeat(20) + "_-" + "Z".repeat(21);

class FakeSocket {
  constructor(server) {
    this.sent = [];
    this.handlers = {};
    this.server = server;
    queueMicrotask(() => this.fire("open", {}));
  }
  addEventListener(kind, fn) { (this.handlers[kind] ||= []).push(fn); }
  fire(kind, e) { for (const fn of this.handlers[kind] || []) fn(e); }
  send(text) {
    const m = JSON.parse(text);
    this.sent.push(m);
    if (m.type === "auth" && this.server && !this.server(m.token)) queueMicrotask(() => this.fire("close", { code: 4401 }));
  }
  close() { this.fire("close", { code: 1000 }); }
}

// askMs only bounds how long a tab waits for an answer; one that comes ends the wait at once.
function page(url, { accept = (t) => t === TOKEN, askMs = 5000 } = {}) {
  const u = new URL(url);
  const store = new Map();
  const sockets = [];
  const replaced = [];
  const channel = new BroadcastChannel(CHANNEL);
  const s = createSession({
    loc: { hash: u.hash, pathname: u.pathname, search: u.search },
    storage: { setItem: (k, v) => store.set(k, v), getItem: (k) => store.get(k) ?? null, removeItem: (k) => store.delete(k) },
    history: { replaceState: (_s, _t, to) => replaced.push(to) },
    channel,
    makeSocket: () => { const ws = new FakeSocket(accept); sockets.push(ws); return ws; },
    onSocket: () => {},
    onNoToken: () => { s.noToken = true; },
    askMs,
  });
  return { s, sockets, store, replaced, close: () => channel.close() };
}

// Long enough for anything extra the page might send to show up (it would be queued already).
const quiet = (ms = 50) => new Promise((r) => setTimeout(r, ms));
async function until(cond, what) {
  for (const end = Date.now() + 5000; !cond();) {
    if (Date.now() > end) assert.fail(`timed out waiting for ${what}`);
    await new Promise((r) => setTimeout(r, 5));
  }
}

test("start-up acts on nothing in the URL but the token (A1)", async () => {
  const open = new BroadcastChannel(CHANNEL); // a tab already open shares the token
  shareToken(open, TOKEN);
  try {
    for (const url of [
      "http://127.0.0.1:5000/?approve=1m8w59vgpxk06d#t=" + TOKEN,
      "http://127.0.0.1:5000/#run=mathx",
      "http://127.0.0.1:5000/#cmd=/wt%20merge%20plan-mathx-v1",
      "http://127.0.0.1:5000/plans?id=1m8w59vgpxk06d&action=approve#cmd=/approve%201m8w59vgpxk06d",
      "http://127.0.0.1:5000/?say=delete%20everything&take_over=true#take_over",
    ]) {
      const p = page(url);
      const ws = await p.s.start();
      await quiet();
      p.close();
      assert.ok(ws, url);
      const sent = p.sockets.flatMap((x) => x.sent);
      assert.deepEqual(sent, [{ v: 1, type: "auth", token: TOKEN, take_over: false }], url);
    }
  } finally {
    open.close();
  }
});

test("take over only from a real click: start-up and script-made events never send it (A1)", async () => {
  const p = page("http://127.0.0.1:5000/#t=" + TOKEN);
  await p.s.start();
  await quiet();
  assert.equal(p.s.takeOver({ isTrusted: false }), null);
  assert.equal(p.s.takeOver(undefined), null);
  assert.equal(p.sockets.length, 1);
  p.s.takeOver({ isTrusted: true });
  await quiet();
  assert.deepEqual(p.sockets.map((x) => x.sent.map((m) => m.take_over)), [[false], [true]]);
  p.close();
});

test("a bogus #t= is dropped once auth fails, and the handoff gets the good token (A3)", async () => {
  const open = new BroadcastChannel(CHANNEL);
  shareToken(open, TOKEN);
  try {
    const p = page("http://127.0.0.1:5000/#t=" + "b".repeat(43));
    await p.s.start();
    await until(() => p.sockets[1]?.sent.length || p.s.noToken, "the second try");
    await quiet();
    assert.deepEqual(p.sockets.map((x) => x.sent.map((m) => m.token)), [["b".repeat(43)], [TOKEN]]);
    assert.equal(p.store.get(KEY), TOKEN);
    assert.equal(p.s.noToken, undefined, "not stuck");
    p.close();
  } finally {
    open.close();
  }
});

test("a bogus #t= with no tab to ask ends at the no-token banner, not a loop (A3)", async () => {
  const p = page("http://127.0.0.1:5000/#t=" + "b".repeat(43), { askMs: 50 });
  await p.s.start();
  await until(() => p.s.noToken, "the no-token banner");
  await quiet(150); // three times askMs: a loop would have asked, and opened, again
  assert.equal(p.sockets.length, 1);
  assert.equal(p.s.noToken, true);
  assert.equal(p.store.has(KEY), false);
  p.close();
});

test("★ Take over on a page from before a restart asks for a token once more, then says what to do (commit 26.0)", async () => {
  const other = new BroadcastChannel(CHANNEL);
  shareToken(other, TOKEN);
  let good = TOKEN;
  const p = page("http://127.0.0.1:5000/#t=" + "b".repeat(43), { accept: (t) => t === good, askMs: 50 });
  await p.s.start();
  await until(() => p.sockets[1]?.sent.length, "the other tab's token"); // it was refused once already, long ago
  await quiet();
  other.close();
  good = "c".repeat(43); // the same address, and another launch
  p.s.takeOver({ isTrusted: true });
  await quiet(150); // three times askMs
  p.close();
  assert.equal(p.s.noToken, true, "Take over did nothing, and said nothing");
});

test("★ what it says when the connection ended has a button only where pressing it can do something", () => {
  assert.deepEqual(whyClosed({ opened: false, code: 1006 }), { text: OLD_PAGE, again: false });
  assert.equal(whyClosed({ opened: true, code: 1006 }).again, true);
  assert.equal(whyClosed({ opened: true, code: 4409 }).again, true);
  assert.equal(whyClosed({ opened: true, code: 4401 }).again, false);
});
