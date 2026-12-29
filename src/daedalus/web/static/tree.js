// The project's history as a tree (commit 25b): the project is the thick line, each plan a line that leaves it and comes back when it's
// added. treelayout.js says where everything sits; this draws it, and says what he picked. ★ Every name is text, and every state is
// written out. It works by keyboard: one stop in the page's order, and the arrow keys along the tree. The list under it says the same.
import { arrange, button, el } from "./dom.js";
import { dots, fold, layout, path } from "./treelayout.js";

const NS = "http://www.w3.org/2000/svg";
const FONTS = { n: '600 16px system-ui, -apple-system, "Segoe UI", sans-serif', s: '14px system-ui, -apple-system, "Segoe UI", sans-serif' };

export function createTree({ doc, box, list, still = { matches: false }, onPick }) {
  const svg = doc.createElementNS(NS, "svg");
  svg.setAttribute("role", "group");
  box.append(svg);
  const known = new Map();
  let pen = null, tree = null, words = {}, picked = "", whole = false, was = null, atNow = true, order = [];
  // ★ Whether he's at "Now" is known from his own scrolling (commit 25e): once the window is narrower, it can't be told from where the box is.
  box.addEventListener("scroll", () => { atNow = box.scrollLeft + box.clientWidth >= box.scrollWidth - 40; });
  function measure(text, kind) {
    const k = `${kind}${text}`;
    if (!known.has(k)) {
      pen = pen || doc.createElement("canvas").getContext("2d");
      pen.font = FONTS[kind];
      known.set(k, Math.ceil(pen.measureText(text).width) + 1);
    }
    return known.get(k);
  }
  const make = (tag, attrs, parent, text) => {
    const e = doc.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
    if (text !== undefined) e.textContent = text;
    if (parent) parent.append(e);
    return e;
  };
  const pointName = (p) => (p.what === "earlier" ? words.earlier : p.title.includes(p.day) ? p.title : `${p.title}, ${p.day}`);

  function pick(key, focus = false) {
    if (key === "earlier" || key === "fewer") {
      whole = key === "earlier";
      draw();
      return;
    }
    picked = key;
    draw();
    if (focus) order.find((o) => o.key === key)?.node.focus();
    onPick(key);
  }
  function move(e, key) {
    const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key], at = order.findIndex((o) => o.key === key);
    if (e.key === "Enter" || e.key === " ") pick(key, true);
    else if (step && order[at + step]) stop(order[at + step], true);
    else if (e.key === "Home" || e.key === "End") stop(order[e.key === "Home" ? 0 : order.length - 1], true);
    else return;
    e.preventDefault();
  }
  function stop(o, focus) { // ★ one of them is in the page's tab order, whichever he was at
    for (const x of order) x.node.setAttribute("tabindex", x === o ? "0" : "-1");
    if (focus) {
      o.node.focus();
      if (o.node.scrollIntoView) o.node.scrollIntoView({ block: "nearest", inline: "nearest", behavior: still.matches ? "auto" : "smooth" });
    }
  }
  function live(node, key, name, x) {
    node.setAttribute("role", "button");
    node.setAttribute("aria-label", name);
    node.setAttribute("aria-pressed", String(key === picked));
    node.addEventListener("click", (e) => { if (e.isTrusted) pick(key); });
    node.addEventListener("keydown", (e) => { if (e.isTrusted) move(e, key); });
    order.push({ key, node, x });
  }

  function draw() {
    const shown = fold(tree, whole), at = layout(shown, { width: box.clientWidth || 0, measure, project: shown.hidden ? words.earlier : words.project });
    const held = order.find((o) => o.node === doc.activeElement)?.key;
    order = [];
    svg.setAttribute("viewBox", `0 0 ${at.width} ${at.height}`);
    svg.setAttribute("width", at.width);
    svg.setAttribute("height", at.height);
    svg.setAttribute("aria-label", `${words.tree}. ${words.keys}`);
    svg.replaceChildren();
    for (const d of at.lines) {
      const g = make("g", { class: `v-line ${d.state}${d.key === picked ? " sel" : ""}` }, svg), way = path(d, at.my);
      const line = make("path", { class: "v-path", d: way }, g);
      make("path", { class: "v-hit", d: way }, g);
      if (was && d.state === "in" && was.has(d.key) && was.get(d.key) !== "in" && !still.matches) { // it draws itself back into the project
        line.setAttribute("pathLength", 1);
        line.setAttribute("class", "v-path v-grow");
      }
      for (const o of dots(d)) make("title", {}, make("circle", { class: "v-dot", cx: o.x, cy: o.y, r: 4.5 }, g), o.title);
      if (d.to === null) make("circle", { class: "v-tip", cx: d.b, cy: d.y, r: 9 }, g);
      const over = d.lane < 0;
      make("text", { class: "v-name", x: d.l0, y: d.y + (over ? -16 : 27) }, g, d.name);
      make("text", { class: `v-state ${d.tone}`, x: d.l0, y: d.y + (over ? -36 : 47) }, g, d.said);
      make("title", {}, g, d.title);
      live(g, d.key, `${d.title}: ${d.said}`, d.x0 + 1);
    }
    make("path", { class: "v-main-line", d: `M${at.xs[0]} ${at.my}L${at.now} ${at.my}` }, svg);
    shown.points.forEach((p, i) => {
      const g = make("g", { class: `v-point ${p.what}${p.key === picked ? " sel" : ""}` }, svg);
      make("circle", { class: "v-near", cx: at.xs[i], cy: at.my, r: 20 }, g);
      make("circle", { class: "v-ring", cx: at.xs[i], cy: at.my, r: p.what === "notes" ? 5 : 9 }, g);
      make("title", {}, g, pointName(p));
      live(g, p.key, pointName(p), at.xs[i]);
    });
    make("text", { class: "v-end", x: at.xs[0] - 16, y: at.my + 5, "text-anchor": "end" }, svg, shown.hidden ? words.earlier : words.project);
    make("text", { class: "v-end", x: at.now + 14, y: at.my + 5 }, svg, words.now);
    order.sort((p, q) => p.x - q.x);
    const here = order.find((o) => o.key === (held || picked)) || order[order.length - 1];
    if (here) stop(here, Boolean(held));
    if (atNow) box.scrollLeft = at.width; // ★ it opens showing "Now", and stays there until he looks elsewhere
    was = new Map(tree.works.map((w) => [w.key, w.state]));
    drawList(shown);
  }

  // The same for a screen reader, and for anyone who'd rather read it: everything there is, the newest first.
  function drawList(shown) {
    const title = (i) => (tree.points[i] ? pointName(tree.points[i]) : "");
    const rows = tree.works.map((w) => ({ key: w.key, at: w.to ?? tree.points.length, text: `${w.title}: ${w.said}. ${w.to === null ? `${words.from} ${title(w.from)}` : `${words.back} ${title(w.to)}`}` }));
    rows.push(...tree.points.map((p, i) => ({ key: p.key, at: i - 0.5, text: pointName(p) })));
    rows.sort((p, q) => q.at - p.at);
    const ul = el(doc, "ul", "v-rows");
    ul.append(...rows.map((r) => {
      const li = el(doc, "li");
      li.append(button(doc, r.text, "linkish", () => pick(r.key)));
      return li;
    }));
    const summary = list.children[0] || el(doc, "summary", "", words.list);
    const less = whole && fold(tree).hidden ? [button(doc, words.fewer, "btn", () => pick("fewer"))] : [];
    arrange(list, [summary, ul, ...less]);
    list.dataset.hidden = shown.hidden;
  }

  return {
    update(next, w) {
      const same = tree && JSON.stringify(next) === JSON.stringify(tree);
      [tree, words] = [next, w];
      if (same) return;
      if (!tree.points.length) {
        svg.replaceChildren();
        return;
      }
      draw();
    },
    pick(key) { // what the page opens on: shown as picked, and nothing asked for
      picked = key;
      if (tree) draw();
    },
    picked: () => picked,
    has: (key) => Boolean(tree) && (tree.works.some((w) => w.key === key) || tree.points.some((p) => p.key === key)),
    fit() { if (tree?.points.length) draw(); },
  };
}
