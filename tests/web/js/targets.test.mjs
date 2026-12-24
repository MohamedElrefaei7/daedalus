// Where an action points in the graph (commit 17b). Run by tests/web/test_js.py.
import { test } from "node:test";
import assert from "node:assert/strict";

import { folderFor, indexGraph, resolve } from "../../../src/daedalus/web/static/targets.js";

const folder = (id, ...files) => ({ id, name: id, at: [0, 0], collapsed: false,
  files: files.map((f) => ({ id: id === "./" ? f : `${id}${f}`, name: f.replace(/\.md$/, ""), note: id.includes(":"), off: [0, 0] })) });
const ix = indexGraph({ project: "alpha", links: [], folders: [
  folder("./", "daedalus.toml"), folder("alpha:", "CONTEXT.md"), folder("alpha:decisions/", "cache.md"),
  folder("alpha:plans/", "mathx-v1.md", "mathx-v2.md"), folder("shared:practices/", "small.md"),
  folder("src/app/", "main.py"), folder("tests/", "test_x.py")] });
const to = (target_kind, target) => resolve(ix, { target_kind, target });

test("each kind of target finds its file or its folder", () => {
  assert.deepEqual(to("file", "src/app/main.py"), { file: "src/app/main.py", folder: "src/app/" });
  assert.deepEqual(to("note", "alpha:decisions/cache.md"), { file: "alpha:decisions/cache.md", folder: "alpha:decisions/" });
  assert.deepEqual(to("note", "cache"), { file: "alpha:decisions/cache.md", folder: "alpha:decisions/" });
  assert.deepEqual(to("folder", "alpha:decisions/"), { folder: "alpha:decisions/" });
  assert.deepEqual(to("folder", "src"), { folder: "src/app/" });
  assert.deepEqual(to("folder", "."), { folder: "./" });
  assert.deepEqual(to("plan", "mathx"), { file: "alpha:plans/mathx-v2.md", folder: "alpha:plans/" });
  assert.deepEqual(to("command", "pytest -q tests/test_x.py::test_a"), { file: "tests/test_x.py", folder: "tests/" });
  assert.deepEqual(to("command", "pytest -q"), { folder: "tests/" });
  assert.deepEqual(to("agent", "mohamed"), { you: true });
  assert.deepEqual(to("agent", "coder"), { agent: "coder" });
  assert.equal(to("file", "(outside the project)"), null);
});

test("a file the graph doesn't draw points at its folder, never at another vault's", () => {
  assert.deepEqual(to("file", "src/app/new.py"), { folder: "src/app/", unknown: true });
  assert.deepEqual(to("file", "src/app/deep/new.py"), { folder: "src/app/", unknown: true });
  assert.deepEqual(to("note", "shared:lessons/x.md"), { folder: "shared:practices/", unknown: true });
  assert.equal(to("note", "gamma:decisions/x.md"), null);
  assert.equal(folderFor(ix, "nowhere/"), "./");
});
