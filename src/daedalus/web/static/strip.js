// The strip above the graph (commit 25d): one block for each plan, what needs him first, and "Handled for you" last.
// ★ It shows what the server sends, as text, in the server's order. A press leads to what the block names, and changes nothing.
import { arrange, button, el } from "./dom.js";

export function createStrip({ doc, box, go }) {
  const nodes = new Map(); // id -> {node, name, says, bar, to}
  const quiet = el(doc, "p", "strip-quiet");
  let words = {};

  function block(id) {
    const v = { node: button(doc, "", "strip-one", () => go(v.to)), name: el(doc, "b"), says: el(doc, "span"), bar: el(doc, "progress"), to: null };
    v.node.append(v.name, v.says, v.bar);
    nodes.set(id, v);
    return v;
  }

  function draw(id, { name, says, tone = "", done = null, parts = 0, to }) {
    const v = nodes.get(id) || block(id);
    v.to = to;
    if (v.name.textContent !== name) v.name.textContent = name;
    if (v.says.textContent !== says) v.says.textContent = says;
    v.says.className = tone;
    v.node.title = name; // a long name is cut on the strip
    v.bar.hidden = done === null;
    v.bar.max = parts || 1;
    v.bar.value = done || 0;
    v.bar.setAttribute("aria-label", words.bar.replace("{done}", done).replace("{parts}", parts));
    return v.node;
  }

  return {
    set(d, handled = 0) { // `handled`: how many rows "Handled for you" has, from the card itself
      box.hidden = !d || !d.blocks;
      if (box.hidden) return;
      words = d.words;
      box.setAttribute("aria-label", words.label);
      box.classList.toggle("quiet", !!d.quiet); // ★ small, once nothing runs and nothing needs him
      const list = d.blocks.map((b) => [b.id, { ...b, to: b.go }]);
      if (d.more) list.push(["more", { name: d.more, says: "", tone: d.more_needs ? "warn" : "", to: { to: "plans", ref: "" } }]);
      if (handled) list.push(["handled", { name: words.handled, says: (handled === 1 ? words.one : words.many).replace("{n}", handled), to: { to: "decision", ref: "handled" } }]);
      for (const id of [...nodes.keys()]) if (!list.some(([k]) => k === id)) nodes.delete(id);
      if (quiet.textContent !== d.quiet) quiet.textContent = d.quiet;
      arrange(box, [...(d.quiet ? [quiet] : []), ...list.map(([id, b]) => draw(id, b))]);
    },
  };
}
