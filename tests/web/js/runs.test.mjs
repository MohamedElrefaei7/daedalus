// The runs panel's logic (commit 14c): check-in buttons and the title badge. Run by tests/web/test_js.py with `node --test`, only when Node is installed.
import { test } from "node:test";
import assert from "node:assert/strict";

import { choiceButtons, titleWithBadge } from "../../../src/daedalus/web/static/runs.js";

test("check-in panels offer exactly the confirm's choices (break 4)", () => {
  const values = (panel, choices) => choiceButtons(panel, choices).map((b) => b.value);
  assert.deepEqual(values("checkin", ["c", "r", "s"]), ["c", "r", "s"], "a config or scheduled check-in: no Accept");
  assert.deepEqual(choiceButtons("checkin", ["c", "r", "s"]).map((b) => b.label), ["Continue", "Redirect", "Stop"]);
  assert.deepEqual(choiceButtons("satisfied", ["a", "s"]).map((b) => b.label), ["Accept as satisfied", "Stop"]);
  assert.deepEqual(values("merge", ["y", "n"]), ["y", "n"]);
  assert.deepEqual(values("guidance", []), [], "free text: no buttons, a text box");
  assert.deepEqual(values("checkin", ["s"]), ["s"], "never more than the server offered");
});

test("a check-in waiting unseen puts a ● in the title", () => {
  assert.equal(titleWithBadge("daedalus · scratch2", true), "● daedalus · scratch2");
  assert.equal(titleWithBadge("daedalus · scratch2", false), "daedalus · scratch2");
});

import { filterFindings } from "../../../src/daedalus/web/static/lintview.js";

test("the Lint tab's filters: by severity and by check", () => {
  const all = [{ severity: "error", check: "link-dangling" }, { severity: "warning", check: "section-empty" },
    { severity: "error", check: "fm-list" }];
  assert.equal(filterFindings(all, "", "").length, 3);
  assert.deepEqual(filterFindings(all, "error", "").map((f) => f.check), ["link-dangling", "fm-list"]);
  assert.deepEqual(filterFindings(all, "", "section-empty").map((f) => f.severity), ["warning"]);
  assert.deepEqual(filterFindings(all, "warning", "fm-list"), []);
});
