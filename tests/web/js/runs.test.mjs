// The runs panel's logic (commit 14c): check-in buttons, the title badge, what a run card offers, the drop rule,
// and the guards table. Run by tests/web/test_js.py with `node --test`, only when Node is installed.
import { test } from "node:test";
import assert from "node:assert/strict";

import { choiceButtons, dropEnabled, guardRows, runOffers, titleWithBadge } from "../../../src/daedalus/web/static/runs.js";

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

test("Resume only for a resumable stop; a failure says to revise the plan", () => {
  assert.deepEqual(runOffers({ resumable: true, resume_blocked: null, stop_reason: "interrupted" }),
    { resume: true, blocked: null, hint: null });
  // Commit 16c: the note is the server's sentence (app/describe.py); the page only places it.
  const held = "Held at a check-in: Resume asks it again.";
  assert.deepEqual(runOffers({ resumable: true, resume_blocked: "running in another process", stop_reason: "checkin",
    note: held }), { resume: true, blocked: "running in another process", hint: held });
  const failed = runOffers({ failed: true, resumable: false, stop_reason: "max_iterations",
    note: "It failed (out of iterations): revise the plan to go further." });
  assert.equal(failed.resume, false);
  assert.match(failed.note, /revise the plan to go further/);
  assert.equal(runOffers({ elsewhere: true, status: "running" }).resume, false);
  assert.equal(runOffers({ closed: true, merged_sha: "abc1234def" }).resume, false);
});

test("dropping unmerged work needs the branch name typed exactly", () => {
  const unmerged = { needs_force: true, branch: "agent/plan-mathx-v1" };
  assert.equal(dropEnabled(unmerged, ""), false);
  assert.equal(dropEnabled(unmerged, "plan-mathx-v1"), false);
  assert.equal(dropEnabled(unmerged, " agent/plan-mathx-v1 "), true);
  assert.equal(dropEnabled({ needs_force: false, branch: "agent/x" }, undefined), true);
});

test("the guards table names every guard, an empty baseline included", () => {
  const rows = guardRows({
    done_when: "pytest -q", exit_code: 1, timed_out: false,
    baseline: "done_when baseline: empty (the red test doesn't exist yet)", suite: "2 tests from the start are gone",
    missing_node_ids: ["tests/test_x.py::test_x"], collected: [3, 2], skipped: [0, 0], xfailed: [1, 0],
    protected_changed: [], protected: ["tests/test_mathx.py"], red_test: "created_by_task", counterfactual: null,
  }, [{ name: "suite", held: false }, { name: "xfailed", held: false }, { name: "collected", held: true }]);
  const byName = Object.fromEntries(rows.map(([k, v, h]) => [k, [v, h]]));
  assert.deepEqual(Object.keys(byName), ["done_when", "done_when baseline", "whole suite", "collected", "skipped",
    "xfailed", "protected", "red test", "counterfactual"]);
  assert.match(byName["done_when baseline"][0], /empty \(/);
  assert.deepEqual(byName["whole suite"], ["2 tests from the start are gone · missing: tests/test_x.py::test_x", false]);
  assert.deepEqual(byName.xfailed, ["1 (baseline 0)", false]);
  assert.equal(byName.protected[0], "unchanged: tests/test_mathx.py");
  assert.equal(byName.counterfactual[0], "not run");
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
