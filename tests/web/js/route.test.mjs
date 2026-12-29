// An address opens a view, and nothing else (commit 20a). Run by tests/web/test_js.py.
import { test } from "node:test";
import assert from "node:assert/strict";

import { route } from "../../../src/daedalus/web/static/route.js";

test("an address names a view, and anything more in it means nothing", () => { // break 6
  assert.deepEqual(route("/"), { view: "work" });
  assert.deepEqual([route("/plans"), route("/plans/")], [{ view: "plans" }, { view: "plans" }]);
  assert.deepEqual(route("/plans/mathx-cli-v2"), { view: "plan", ref: "mathx-cli-v2" });
  assert.deepEqual([route("/versions"), route("/versions/")], [{ view: "versions" }, { view: "versions" }]);
  for (const odd of ["/versions/add", "/versions/plan:x", "/plans/x-v1/approve", "/plans/x-v1/merge", "/plans/../classic", "/plans/%2e%2e", "/plans/<img>", "/plans/x y"]) {
    assert.equal(route(odd).view, "work", `an address did more than name a plan: ${odd}`);
  }
});
