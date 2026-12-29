// Two or three options side by side (commit 25c), the same in a decision and in a plan: what he gets, what he gives up, how much extra work it
// is, and one way to choose it. The server sends every word; it's all text here. On a narrow panel they go under each other (workspace.css).
import { button, el } from "./dom.js";

// c: {options, others, none}. choose(o): the control under an option.
export function compare(doc, c, words, choose, openNote = null) {
  if (!c.options.length) return [];
  const wide = el(doc, "div", "cmp-in"), box = el(doc, "div", `cmp n${c.options.length}`);
  wide.append(box);
  box.append(...c.options.map((o) => {
    const one = el(doc, "div", o.why ? "cmp-one first" : "cmp-one");
    const facts = el(doc, "dl");
    for (const [name, text] of [[words.get, o.good], [words.give_up, o.but], [words.extra, o.extra]]) facts.append(el(doc, "dt", "", name), el(doc, "dd", "", text));
    one.setAttribute("role", "group");
    one.setAttribute("aria-label", o.name);
    one.append(...(o.why ? [el(doc, "em", "", words.suggested)] : []), el(doc, "h4", "", o.name), ...(o.why ? [el(doc, "p", "cmp-why", o.why)] : []),
      ...(o.why && o.ref && openNote ? [button(doc, words.open, "linkish basis", () => openNote(o.ref))] : []), ...(o.basis ? [el(doc, "p", "dim cmp-why", o.basis)] : []), facts, choose(o));
    return one;
  }));
  return [wide, ...[c.none, c.others].filter(Boolean).map((t) => el(doc, "p", "dim cmp-note", t))];
}
