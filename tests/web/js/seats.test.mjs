// A clear graph (commit 23a): who sits where, and which lines there are. Run by tests/web/test_js.py; the sizes are measured in
// tests/web/test_seats.py.
import test from "node:test";
import assert from "node:assert/strict";
import { createGraph } from "../../../src/daedalus/web/static/graph.js";
import { seat } from "../../../src/daedalus/web/static/seats.js";
import { all, fakeDoc } from "./fakedom.mjs";

const folder = (id, ...names) => ({ id, name: id.replace(/\/$/, ""), collapsed: false, files: names.map((n) => ({ id: id + n, name: n, note: false })) });
const PROJECT = {
  project: "p", agents: { orchestrator: {}, backend: { "src/": 3 }, docs: { "docs": 2 }, tests: { "tests/": 2 } },
  links: [["src/a.py", "tests/a.py"], ["src/b.py", "tests/a.py"], ["docsguide.md", "src/a.py"], ["src/a.py", "src/b.py"], ["web/x.js", "web/y.js"]],
  folders: [folder("docs", "guide.md", "more.md"), folder("src/", "a.py", "b.py", "c.py"), folder("tests/", "a.py", "b.py"), folder("web/", "x.js", "y.js"), folder("infra/", "z.toml")],
};
function page(given = PROJECT, size = [1440, 640]) {
  const doc = fakeDoc();
  const svg = doc.createElement("svg");
  Object.assign(svg, { clientWidth: size[0], clientHeight: size[1] });
  let acts = [];
  const graph = createGraph({ doc, svg, still: { matches: true }, later() {}, onAgent() {}, onPress() {}, onUnknown() {},
    feed: { of: (a) => ({ view: () => (a === "backend" ? acts : []) }) } });
  const team = (g) => Object.keys(g.agents).map((slug) => ({ slug, name: slug, asking: false, from: { files: [] }, doing: "" }));
  graph.setGraph(given);
  graph.setAgents(team(given));
  const run = () => { for (let i = 0; i < 30; i += 1) graph.frame(1 / 30); };
  run();
  const node = (id) => all(svg, (e) => e.classList.contains("n") && e.dataset.id === id)[0];
  return { svg, graph, run, team, node, places: () => JSON.stringify([...graph.seated().agents]),
    begin(list) { acts = list; graph.draw(); run(); },
    ties: () => all(svg, (e) => e.className === "tr").map((e) => e.getAttribute("data-tie")).sort(),
    lit: () => all(svg, (e) => e.classList.contains("tie")).map((e) => e.dataset.id).sort(),
    named: () => all(svg, (e) => e.classList.contains("tie") && e.classList.contains("named")).map((e) => e.dataset.id) };
}

test("★ at rest, files join through their folders: no line runs between two files", () => {
  const { svg, graph } = page();
  const files = [...graph.seated().files.values()].map((p) => p.map((v) => v.toFixed(1)).join());
  const ends = all(svg, (e) => e.classList.contains("lk")).map((e) => {
    const v = e.tag === "line" ? ["x1", "y1", "x2", "y2"].map((k) => Number(e.getAttribute(k))) : e.attrs.d.match(/-?\d+(\.\d+)?/g).map(Number);
    return [v.slice(0, 2), v.slice(-2)].map((p) => p.map((x) => x.toFixed(1)).join());
  });
  assert.ok(ends.length > 0 && !ends.some(([a, b]) => files.includes(a) && files.includes(b)), "a line runs from a file to a file");
  assert.deepEqual(all(svg, (e) => e.classList.contains("road")).map((e) => e.getAttribute("data-road")).sort(), ["docs>src/", "src/>tests/"],
    "two folders with linked files have one line, however many links there are");
});

test("★ pointing at a file lights what the index links it to, and nothing else", () => {
  const p = page();
  const index = JSON.stringify(p.graph.index().graph.links);
  p.node("src/a.py").listeners.pointerenter();
  assert.deepEqual(p.lit(), ["docs", "docsguide.md", "src/", "src/a.py", "src/b.py", "tests/", "tests/a.py"], "not what the index has");
  assert.deepEqual(p.ties(), ["docs>src/", "docsguide.md", "src/>tests/", "src/a.py", "src/b.py", "tests/a.py"], "file, folder, folder, file");
  for (const id of ["docsguide.md", "tests/a.py", "src/b.py"]) assert.ok(p.named().includes(id), `${id} has no name`);
  p.node("src/a.py").listeners.pointerleave();
  assert.deepEqual([p.lit(), p.ties()], [[], []]);
  p.node("src/c.py").listeners.focus();
  assert.deepEqual([p.lit(), p.ties()], [[], []], "it isn't linked to anything");
  p.node("src/c.py").listeners.blur();
  p.node("tests/").listeners.pointerenter();
  assert.deepEqual(p.lit(), ["src/", "src/a.py", "src/b.py", "tests/", "tests/a.py"], "a folder: everything in it");
  assert.equal(JSON.stringify(p.graph.index().graph.links), index, "the links themselves changed");
});

test("★ an agent called docs and the folder docs are each in their own place", () => {
  const { svg, graph, node } = page();
  const at = all(svg, (e) => e.className === "ag").find((e) => e.dataset.id === "agent docs").attrs.transform.match(/-?\d+(\.\d+)?/g).map(Number);
  const box = node("docs").children[0];
  const middle = [Number(box.attrs.x) + Number(box.attrs.width) / 2, Number(box.attrs.y) + Number(box.attrs.height) / 2];
  const [f, a] = [graph.seated().folders.get("docs"), graph.seated().agents.get("docs")];
  assert.ok(Math.hypot(middle[0] - f.x, middle[1] - f.y) < 1 && Math.hypot(at[0] - a[0], at[1] - a[1]) < 1, "one is drawn where the other is");
  assert.ok(Math.hypot(middle[0] - at[0], middle[1] - at[1]) > 60, "one is drawn where the other is");
});

test("★ agents move when the roster, the folders or the window change, and not when work starts", () => {
  const p = page();
  const first = p.places();
  p.begin([{ span: "1", kind: "write", target: "src/a.py", target_kind: "file" }, { span: "2", kind: "read", target: "tests/b.py", target_kind: "file" }]);
  p.graph.setGraph(structuredClone(PROJECT));
  p.graph.setAgents(p.team(PROJECT).map((a) => ({ ...a, doing: "Writing", asking: true })));
  p.graph.redraw(); // as any change of the stage does
  p.run();
  assert.equal(p.places(), first, "a task that started moved an agent");
  assert.equal(page().places(), first, "the same project, another place");
  const more = structuredClone(PROJECT);
  more.folders[1].files.push({ id: "src/d.py", name: "d.py", note: false });
  const next = page(more);
  assert.equal(next.places(), first, "one more file moved an agent");
  for (const [id, at] of p.graph.seated().files) if (!id.startsWith("src/")) assert.deepEqual(next.graph.seated().files.get(id), at, `${id} moved`);
  assert.notEqual(page(PROJECT, [1000, 500]).places(), first);
});

test("agents change seats until no two of them would both be better off", () => {
  const spots = [[0, 0], [100, 0], [200, 0], [300, 0]];
  const want = new Map([["a", [300, 0]], ["b", [200, 0]], ["c", [100, 0]], ["d", [0, 0]]]);
  assert.deepEqual(seat(["a", "b", "c", "d"], spots, want), ["d", "c", "b", "a"]);
});

test("the arrow keys go through the folders and their files; Tab stops at the graph once", () => {
  const { svg, graph, node } = page();
  assert.equal(all(svg, (e) => e.classList.contains("n") && e.getAttribute("tabindex") === "0").length, 1);
  const press = (id, key) => { let kept = false; node(id).listeners.keydown({ key, preventDefault() { kept = true; } }); return kept && svg.doc.activeElement.dataset.id; };
  assert.deepEqual([press("docs", "ArrowRight"), press("src/", "ArrowDown"), press("src/a.py", "ArrowLeft"), press("src/c.py", "ArrowUp")], ["src/", "src/a.py", "src/c.py", "src/"]);
  assert.ok(graph.index());
});

test("an agent that joins while another page is open has its place when he comes back", () => { // Claude, while he's on the Plans page
  const p = page();
  const hidden = { ...PROJECT, agents: { ...PROJECT.agents, claude: {} } };
  Object.assign(p.svg, { clientWidth: 0, clientHeight: 0 });
  p.graph.redraw();
  p.graph.setAgents(p.team(hidden));
  p.graph.setGraph(hidden);
  p.run();
  const bad = () => all(p.svg, (e) => Object.values(e.attrs).some((v) => v.includes("NaN")));
  assert.equal(bad().length, 0, "it was drawn at no place");
  Object.assign(p.svg, { clientWidth: 1440, clientHeight: 640 });
  p.graph.redraw();
  p.run();
  assert.ok(p.graph.seated().agents.has("claude") && !bad().length);
});
