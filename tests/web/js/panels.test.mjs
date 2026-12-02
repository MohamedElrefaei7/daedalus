// The context panel's logic (commit 14b): checkbox states, what a click sends, B2's expansion, and the filter.
// Plain functions, so no DOM is needed. Run by tests/web/test_js.py with `node --test`, only when Node is installed.
import { test } from "node:test";
import assert from "node:assert/strict";

import { approx, expand, nodeState, toggle, visible } from "../../../src/daedalus/web/static/tree.js";

const file = (path, extra = {}) => ({ kind: "file", path, tracked: true, checkable: true, ...extra });
const dir = (path, extra = {}) => ({ kind: "dir", path, checkable: true, ...extra });
const code = (path) => ({ kind: "code", path });

test("checkbox states: checked, inherited, indeterminate, unchecked", () => {
  const set = [code("src/pkg/"), code("tests/test_a.py")];
  assert.equal(nodeState(set, dir("src/pkg/")), "checked");
  assert.equal(nodeState(set, file("src/pkg/mod.py")), "inherited");
  assert.equal(nodeState(set, dir("src/pkg/sub/")), "inherited");
  assert.equal(nodeState(set, dir("src/")), "indeterminate", "a folder with some of its contents in the set");
  assert.equal(nodeState(set, dir("tests/")), "indeterminate");
  assert.equal(nodeState(set, file("tests/test_a.py")), "checked");
  assert.equal(nodeState(set, file("README.md")), "unchecked");
  assert.equal(nodeState(set, file("src/pkg/new.py", { tracked: false })), "unchecked",
    "an untracked file isn't inside a folder entry");
  const notes = [{ kind: "note", path: "alpha:concepts/spec.md" }];
  assert.equal(nodeState(notes, { kind: "note", path: "alpha:concepts/spec.md", checkable: true }), "checked");
  assert.equal(nodeState(notes, { kind: "dir", path: "alpha:concepts/", checkable: false }), "indeterminate");
  assert.equal(nodeState(notes, { kind: "dir", path: "alpha:goals/", checkable: false }), "disabled");
});

test("secrets are visible but can't be checked, even inside a checked folder (break 2)", () => {
  const secret = file("config/.env", { checkable: false, why: "'.env' matches the secrets deny list (.env)" });
  for (const set of [[], [code("config/")]]) {
    assert.equal(nodeState(set, secret), "disabled");
    assert.equal(toggle(set, secret), null, "a click sends nothing");
  }
});

test("a click adds, removes, or (inside a checked folder) unchecks with one command", () => {
  const set = [code("src/pkg/")];
  assert.deepEqual(toggle(set, file("README.md")), { name: "context_add", args: { paths: ["README.md"] } });
  assert.deepEqual(toggle(set, dir("src/pkg/")), { name: "context_rm", args: { paths: ["src/pkg/"] } });
  assert.deepEqual(toggle(set, file("src/pkg/mod.py")), { name: "context_rm", args: { paths: ["src/pkg/mod.py"] } });
  const n = { kind: "note", path: "alpha:concepts/spec.md", checkable: true };
  assert.deepEqual(toggle([], n, true), { name: "context_add", args: { paths: ["alpha:concepts/spec.md"], with_code: true } });
});

const TREE = {
  "src/": ["src/scratch2/", "src/top.py"],
  "src/scratch2/": ["src/scratch2/__init__.py", "src/scratch2/mathx.py", "src/scratch2/util/"],
  "src/scratch2/util/": ["src/scratch2/util/a.py", "src/scratch2/util/b.py"],
};
const children = (d) => TREE[d] || [];
const paths = (set) => set.map((e) => e.path).sort();

test("B2: unchecking one file of a checked folder keeps every sibling, as explicit entries (break 11)", () => {
  const out = expand([code("src/scratch2/"), code("README.md")], "src/scratch2/mathx.py", children);
  assert.deepEqual(paths(out), ["README.md", "src/scratch2/__init__.py", "src/scratch2/util/"]);
});

test("B2: unchecking a file two levels down expands each level", () => {
  const out = expand([code("src/")], "src/scratch2/util/a.py", children);
  assert.deepEqual(paths(out), ["src/scratch2/__init__.py", "src/scratch2/mathx.py", "src/scratch2/util/b.py", "src/top.py"]);
});

test("B2: unchecking a folder inside a checked folder, and an explicit entry", () => {
  assert.deepEqual(paths(expand([code("src/")], "src/scratch2/", children)), ["src/top.py"]);
  assert.deepEqual(paths(expand([code("src/top.py")], "src/top.py", children)), []);
});

test("the filter keeps matches and every folder above them", () => {
  const loaded = ["code|src/", "code|src/scratch2/", "code|src/scratch2/mathx.py", "code|src/top.py",
    "vault|alpha:concepts/", "vault|alpha:concepts/mathx-cli-spec.md"];
  const shown = visible(loaded.map((p) => p.split("|")[1]), "MATHX");
  assert.deepEqual([...shown].sort(), ["alpha:concepts/", "alpha:concepts/mathx-cli-spec.md", "src/", "src/scratch2/",
    "src/scratch2/mathx.py"]);
  assert.equal(visible(["a", "b"], "  ").size, 2, "an empty filter shows everything");
  assert.equal(approx(1234), "≈ 1,234 tokens");
});
