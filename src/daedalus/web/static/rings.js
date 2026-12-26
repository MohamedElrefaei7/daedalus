// Today's tokens by agent (commit 22.0): two rings, input outside and output inside, and the table that names them.
// ★ The rows are the server's, and nothing here counts: a slice is its row's share, and "Other" is the rows it stands for.
import { el } from "./dom.js";

const NS = "http://www.w3.org/2000/svg";
export const BIGGEST = 6; // past this many agents, the smallest are one slice
export const TONES = 10; // colors.css: --a1 to --a10, and --a0 for "Other"
const C = 74; // the middle

// Tones past the last one start again: the names in the table and the gaps between slices tell them apart.
export const tone = (colour) => (colour ? `tone-${((colour - 1) % TONES) + 1}` : "tone-0");

// The slices of both rings, in one order. `rows`: {name, colour, input, output}, most first.
export function slices(rows) {
  const big = rows.length > BIGGEST ? rows.slice(0, BIGGEST) : rows;
  const rest = rows.slice(big.length);
  if (!rest.length) return big.map((r) => ({ ...r, tone: tone(r.colour) }));
  const sum = (k) => rest.reduce((s, r) => s + r[k], 0);
  return [...big.map((r) => ({ ...r, tone: tone(r.colour) })), { name: "Other", input: sum("input"), output: sum("output"), tone: "tone-0" }];
}

// One slice of a ring, from angle a to b (0 is up, clockwise). Drawn in two halves, so a whole ring can be drawn too.
export function wedge(R, r, a, b) {
  const p = (q, t) => `${(C + q * Math.sin(t)).toFixed(2)} ${(C - q * Math.cos(t)).toFixed(2)}`;
  const m = (a + b) / 2;
  return `M${p(R, a)}A${R} ${R} 0 0 1 ${p(R, m)}A${R} ${R} 0 0 1 ${p(R, b)}L${p(r, b)}A${r} ${r} 0 0 0 ${p(r, m)}A${r} ${r} 0 0 0 ${p(r, a)}Z`;
}

export function ring(parts, key, R, r) {
  const total = parts.reduce((s, x) => s + x[key], 0);
  let at = 0;
  return parts.filter((x) => x[key] > 0).map((x) => {
    const from = at;
    at += (x[key] / total) * 2 * Math.PI;
    return { ...x, d: wedge(R, r, from, at), share: x[key] / total };
  });
}

export function createRings({ doc, box, button, panel }) {
  let rows = [];
  let shown = "";
  let pinned = false; // he pressed it, so it stays until he presses again, elsewhere, or Escape

  function draw() {
    const text = JSON.stringify(rows);
    if (panel.hidden || text === shown) return;
    shown = text;
    const parts = slices(rows);
    const svg = doc.createElementNS(NS, "svg");
    svg.setAttribute("viewBox", "0 0 148 148");
    svg.setAttribute("aria-hidden", "true"); // the table says the same
    for (const [key, what, R, r] of [["input", "input", 73, 53], ["output", "output", 47, 27]]) {
      for (const s of ring(parts, key, R, r)) {
        const path = doc.createElementNS(NS, "path");
        path.setAttribute("d", s.d);
        path.setAttribute("class", `slice ${s.tone}`);
        const title = doc.createElementNS(NS, "title");
        title.textContent = `${s.name}: ${s[key].toLocaleString("en-US")} ${what} tokens, ${Math.round(s.share * 100)}%`;
        path.append(title);
        svg.append(path);
      }
    }
    const table = el(doc, "table");
    const head = el(doc, "tr");
    head.append(...["Agent", "↑ Input", "↓ Output"].map((t) => el(doc, "th", "", t)));
    table.append(head, ...rows.map((r, i) => {
      const tr = el(doc, "tr");
      const name = el(doc, "td");
      name.append(el(doc, "i", rows.length > BIGGEST && i >= BIGGEST ? "tone-0" : tone(r.colour)), r.name);
      tr.append(name, el(doc, "td", "", r.input.toLocaleString("en-US")), el(doc, "td", "", r.output.toLocaleString("en-US")));
      return tr;
    }));
    const both = el(doc, "div", "rings");
    both.append(svg, table);
    const grey = rows.length - BIGGEST;
    panel.replaceChildren(...(rows.length ? [both] : []), el(doc, "p", "dim", rows.length
      ? `Outer ring: input. Inner ring: output. Today only.${grey > 1 ? ` The ${grey} smallest are together as “Other”.` : grey === 1 ? " The smallest is “Other”." : ""}`
      : "Nothing has used any tokens today."));
  }

  function open(yes) {
    if (!yes) pinned = false;
    panel.hidden = !yes;
    button.setAttribute("aria-expanded", String(yes));
    draw();
  }

  box.addEventListener("pointerenter", (e) => { if (e.pointerType === "mouse") open(true); });
  box.addEventListener("pointerleave", (e) => { if (e.pointerType === "mouse" && !pinned) open(false); });
  button.addEventListener("focus", () => open(true));
  button.addEventListener("blur", () => { if (!pinned) open(false); });
  button.addEventListener("click", () => {
    const close = pinned;
    open(!close);
    pinned = !close;
  });
  doc.addEventListener("click", (e) => { if (!panel.hidden && !box.contains(e.target)) open(false); });
  doc.addEventListener("keydown", (e) => { if (e.key === "Escape" && !panel.hidden) open(false); });

  return {
    set(to) {
      rows = to;
      draw();
    },
  };
}
