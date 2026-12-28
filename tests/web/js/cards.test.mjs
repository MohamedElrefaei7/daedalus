// Action cards (commit 16a): the server's words as text, the control before Do it, and nothing but a real click
// sends. Run by tests/web/test_js.py with `node --test`, only when Node is installed.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

import { buildCard, canDo, response } from "../../../src/daedalus/web/static/cards.js";

// A tiny document: enough for buildCard, and setting innerHTML anywhere throws.
function fakeDoc() {
  const all = [];
  const make = (tag) => {
    const e = {
      tag, className: "", children: [], dataset: {}, listeners: {}, disabled: false, hidden: false, type: "",
      checked: false, value: "", _text: "",
      append(...kids) { this.children.push(...kids); },
      addEventListener(name, fn) { this.listeners[name] = fn; },
      get textContent() { return this._text + this.children.map((c) => c.textContent).join(""); },
      set textContent(v) { this._text = String(v); this.children = []; },
      set innerHTML(_v) { throw new Error("a card never sets innerHTML"); },
    };
    all.push(e);
    return e;
  };
  return { createElement: make, all };
}

const find = (doc, cls) => doc.all.filter((e) => e.className.split(" ").includes(cls));

const MERGE = {
  id: "c1", act: "wt_merge", heading: "Merge agent/plan-x-v1 into your checkout of alpha with a merge commit (--no-ff).",
  facts: ["Branch: agent/plan-x-v1", "Commits ahead of your checkout: 2"], note: "<b>tidy up</b> a branch",
  control: null, expires_in_s: 1800,
};

test("the card's heading and facts are the server's, as text; DeepSeek's note sits below, labelled", () => {
  const doc = fakeDoc();
  const v = buildCard(doc, MERGE, () => {});
  assert.equal(find(doc, "card-heading")[0].textContent, MERGE.heading);
  assert.deepEqual(find(doc, "card-facts")[0].children.map((c) => c.textContent), MERGE.facts);
  const says = find(doc, "card-says")[0];
  assert.equal(says.textContent, "DeepSeek says: <b>tidy up</b> a branch", "markup stays text");
  const order = v.box.children.map((c) => c.className);
  assert.ok(order.indexOf("card-says") > order.indexOf("card-buttons"), "below the buttons, never the heading");
});

test("Do it waits for the card's control: the acceptance tick, or the branch typed exactly", () => {
  assert.equal(canDo(null), true);
  const tick = { kind: "tick", label: "I accept these 2 new decisions as precedent", n: 2 };
  assert.equal(canDo(tick, {}), false);
  assert.equal(canDo(tick, { tick: true }), true);
  const typed = { kind: "typed", branch: "agent/x", label: "type it" };
  assert.equal(canDo(typed, { typed: "agent/" }), false);
  assert.equal(canDo(typed, { typed: " agent/x " }), true);
  assert.equal(canDo({ kind: "other" }, { tick: true }), false, "an unknown control never enables Do it");
  const doc = fakeDoc();
  const v = buildCard(doc, { ...MERGE, control: tick }, () => {});
  assert.equal(v.doIt.disabled, true);
  const box = doc.all.find((e) => e.type === "checkbox");
  box.checked = true;
  box.listeners.change();
  assert.equal(v.doIt.disabled, false);
});

test("the field for the branch's name has a line of its own, and typing the name enables Do it", () => {
  const doc = fakeDoc();
  const branch = "agent/plan-calc-command-v1";
  const v = buildCard(doc, { ...MERGE, control: { kind: "typed", branch, label: `${branch} has work that isn't merged` } }, () => {});
  const field = doc.all.find((e) => e.placeholder === branch);
  const line = doc.all.find((e) => e.className.split(" ").includes("card-control"));
  assert.ok(line.className.split(" ").includes("typed"), "beside so long a label it has no width");
  field.value = branch;
  field.listeners.input();
  assert.equal(v.doIt.disabled, false);
});

test("only a real click sends, and it sends a card_response with the control's value", () => {
  const sent = [];
  const v = buildCard(fakeDoc(), { ...MERGE, control: { kind: "typed", branch: "agent/x", label: "type it" } },
    (m) => sent.push(m));
  v.state.typed = "agent/x";
  v.refresh();
  v.doIt.listeners.click({ isTrusted: false });
  assert.deepEqual(sent, [], "a scripted click sends nothing");
  v.doIt.listeners.click({ isTrusted: true });
  v.cancel.listeners.click({ isTrusted: true });
  assert.deepEqual(sent, [
    { type: "card_response", id: "c1", choice: "do", tick: false, typed: "agent/x" },
    { type: "card_response", id: "c1", choice: "cancel", tick: false, typed: "" },
  ]);
  assert.deepEqual(response({ id: "c2" }, "do", { tick: "yes" }).tick, false, "only true is a tick");
});

test("the input box completes and suggests no slash command", () => {
  for (const [script, page] of [["workspace.js", "index.html"]]) {
    const app = readFileSync(new URL(`../../../src/daedalus/web/static/${script}`, import.meta.url), "utf8");
    const html = readFileSync(new URL(`../../../src/daedalus/web/static/${page}`, import.meta.url), "utf8");
    assert.equal(/complete\.js|els\.suggest|\$\("suggest"\)|key === "Tab"/.test(app), false);
    assert.equal(/id="suggest"|type \//.test(html), false);
  }
});

test("Cancel on a drafted change's card asks for a reason first: only Reject sends, and it rejects", () => {
  const sent = [];
  const draft = { ...MERGE, id: "c9", act: "apply_proposal", rejects: true };
  const v = buildCard(fakeDoc(), draft, (m) => sent.push(m));
  assert.equal(v.why.hidden, true, "the reason step is hidden until Cancel");
  v.cancel.listeners.click({ isTrusted: true });
  assert.deepEqual(sent, [], "one click on Cancel rejects nothing");
  assert.equal(v.why.hidden, false, "it asks for the reason");
  v.back.listeners.click({ isTrusted: true });
  assert.equal(v.why.hidden, true, "Back puts the buttons back");
  v.cancel.listeners.click({ isTrusted: true });
  v.reason.value = "  we have one already ";
  v.why.listeners.submit({ isTrusted: true, preventDefault() {} });
  assert.deepEqual(sent, [
    { type: "card_response", id: "c9", choice: "cancel", tick: false, typed: "", reason: "we have one already" },
  ]);
});

test("an edit to a decision carries the server's precedent badge, as text, above the heading", () => {
  const doc = fakeDoc();
  const card = {
    id: "c20", act: "apply_proposal", heading: "Edit the accepted decision “CLI parses each operand as int…”: fill in Consequences",
    facts: ["@@ -20,0 +21,1 @@", "+- Whole numbers print as ints."], note: "", control: null, expires_in_s: 1800,
    rejects: true, badge: "precedent",
  };
  const v = buildCard(doc, card, () => {});
  const badge = find(doc, "card-badge");
  assert.equal(badge.length, 1, "an edit to a decision shows its precedent badge");
  assert.equal(badge[0].textContent, "precedent");
  const order = v.box.children.map((c) => c.className);
  assert.ok(order.indexOf("card-badge") < order.indexOf("card-heading"), "the badge comes first");
  assert.ok(v.box.className.split(" ").includes("has-badge"));
  const plain = fakeDoc();
  buildCard(plain, { ...card, badge: "" }, () => {});
  assert.equal(find(plain, "card-badge").length, 0, "no badge unless the server sends one");
});
