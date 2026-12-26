// The real graph, drawn on a small document, for tests/web/test_names.py: which names show, and where. Reads the server's
// graphs as JSON lines from stdin; writes what's wrong, as JSON.
import { createInterface } from "node:readline";
import { createGraph } from "../../../src/daedalus/web/static/graph.js";
import { all, byClass, fakeDoc } from "./fakedom.mjs";

const WIDTHS = [[1440, 640], [1100, 560], [880, 440], [400, 440]];
const wide = (t) => Math.ceil([...t].length * 7.3) + 1; // as fakedom's canvas and graph.js measure
const num = (e, k) => Number(e.getAttribute(k));

function boxes(svg) {
  const names = all(svg, (e) => e.className === "nl" && e.parent.classList.contains("named"))
    .map((e) => ({ t: e.textContent, x: num(e, "x"), y: num(e, "y") - 13, w: wide(e.textContent), h: 17 }));
  const over = all(svg, (e) => e.className === "tipbox" || e.className === "b")
    .map((e) => ({ t: "(on hover)", x: num(e, "x"), y: num(e, "y"), w: num(e, "width"), h: num(e, "height") }));
  return { names, over };
}
const hit = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;

const wrong = [];
let shown = 0;
let drawn = 0;
let i = 0;
for await (const line of createInterface({ input: process.stdin })) {
  const g = JSON.parse(line);
  for (const [W, H] of WIDTHS) {
    const doc = fakeDoc();
    const svg = doc.createElement("svg");
    Object.assign(svg, { clientWidth: W, clientHeight: H });
    const files = g.folders.flatMap((f) => (f.collapsed ? [] : f.files.map((x) => x.id)));
    const agents = Object.entries(g.agents).map(([slug, at]) => ({ slug, name: slug, at, asking: false, from: { files: [] },
      doing: "Waiting for you: Should a saved trip keep the fares it had when it was saved, or look them up again?" }));
    let acts = [];
    let hidden = 0;
    const graph = createGraph({ doc, svg, still: { matches: true }, later() {}, onAgent() {}, onPress() {}, onUnknown() {},
      onHidden: (n) => { hidden = n; }, feed: { of: (slug) => ({ view: () => (slug === "backend" ? acts : []) }) } });
    const look = (what) => {
      const { names, over } = boxes(svg);
      const say = (why) => wrong.push(`project ${i}, ${W} px, ${what}: ${why}`);
      names.forEach((a, n) => {
        for (const b of [...names.slice(n + 1), ...over]) if (hit(a, b)) say(`“${a.t}” overlaps “${b.t}”`);
      });
      for (const b of [...names, ...over]) if (b.x < 0 || b.y < 0 || b.x + b.w > W || b.y + b.h > H) say(`“${b.t}” is off the stage`);
      shown += names.length;
      return names.map((n) => n.t);
    };
    graph.setGraph(g);
    graph.setAgents(agents);
    look("nothing happening");
    if (files.length) {
      acts = files.filter((_, k) => k % 7 === i % 7).slice(0, 4).map((f, k) => ({ span: String(k), kind: "read", target: f, target_kind: "file" }));
      graph.draw();
      const names = look("reading");
      if (acts.length && !acts.some((a) => names.some((n) => n.slice(0, 4) === a.target.split("/").pop().slice(0, 4)))) wrong.push(`project ${i}, ${W} px: none of the files being read has its name`);
      const at = (id) => svg.children.flatMap((l) => l.children).find((e) => e.dataset.id === id);
      graph.setChoosing(true);
      const inSet = files.filter((_, k) => k % 5 === 0);
      graph.setSeen({ files: Object.fromEntries(inSet.map((f) => [f, "Reads the trips it saves, and writes them back when a fare changes"])), folders: [] });
      const now = look("choosing");
      drawn = g.folders.length + files.length;
      if (now.length + hidden !== drawn) wrong.push(`project ${i}, ${W} px: it says ${hidden} names are hidden, and ${drawn - now.length} are`);
      for (const f of [files[0], inSet[inSet.length - 1], files[files.length - 1]]) {
        at(f).listeners.pointerenter();
        const whole = f.split("/").pop();
        const tip = all(svg, (e) => e.className === "tip").map((e) => e.textContent).join("");
        if (tip.replaceAll(" ", "") !== whole.replaceAll(" ", "")) wrong.push(`project ${i}, ${W} px: pointing at ${f} shows “${tip}”`);
        look(`pointing at ${f}`);
        at(f).listeners.pointerleave();
      }
      graph.setChoosing(false);
    }
    at2(svg, agents[agents.length - 1].slug).listeners.pointerenter();
    look("pointing at an agent");
    if (!byClass(svg, "callout")) wrong.push(`project ${i}: no name for the agent`);
  }
  i += 1;
}
function at2(svg, slug) { return all(svg, (e) => e.dataset.id === `agent ${slug}`)[0]; }
process.stdout.write(JSON.stringify({ wrong: wrong.slice(0, 12), count: wrong.length, shown, projects: i }));
