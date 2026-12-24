// What waits for Mohamed, and what was answered without him (commit 19b), in the orchestrator's window. ★ An item shows
// the orchestrator's summary and the server's facts side by side, each labelled, and the facts are always whole. The server
// sends every word and every button; it's all text here. A box is changed in place, so what he's typing stays.
import { choiceButtons } from "./runs.js";

function el(doc, tag, cls, text) {
  const e = doc.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

// One field and its button: the words go with the server's id, on a real click or Enter only.
function form(doc, { label, hint, submit }) {
  const row = el(doc, "form", "choices");
  const input = el(doc, "input");
  const ok = el(doc, "button", "", label);
  input.type = "text";
  input.setAttribute("aria-label", hint);
  input.placeholder = hint;
  row.append(input, ok);
  row.addEventListener("submit", (e) => {
    e.preventDefault();
    const text = input.value.trim();
    if (e.isTrusted && text) submit(text);
  });
  return { row, controls: [input, ok] };
}

// act(name, args): a command of Mohamed's, through the server. confirm(id, answer): his answer to a check-in, by its id.
export function createItems(doc, box, act, confirm = () => {}) {
  const open = new Map(); // id -> {node, parts, controls, shown}
  let enabled = false;

  function build(item) {
    const node = el(doc, "div", "item");
    const kind = el(doc, "div", "item-kind", item.label);
    const heading = el(doc, "div", "card-heading");
    const says = el(doc, "div", "item-says");
    const facts = el(doc, "div", "item-facts");
    const claude = el(doc, "div", "item-claude");
    const choices = el(doc, "div", "choices");
    node.append(kind, heading, says, facts, claude, choices);
    const own = item.field ? form(doc, { label: "Answer", hint: "Your own answer", submit: (text) => act("answer", { id: item.id, text }) }) : null;
    if (own) node.append(own.row);
    return { node, parts: { heading, says, facts, claude, choices }, fixed: own ? own.controls : [], controls: [], shown: "" };
  }

  function fill(v, item) {
    const text = JSON.stringify(item);
    if (text === v.shown) return;
    v.shown = text;
    const { heading, says, facts, claude, choices } = v.parts;
    heading.textContent = item.heading;
    says.replaceChildren(el(doc, "div", "item-part", "The orchestrator's summary"),
      el(doc, "div", item.summary ? "said" : "dim", item.summary || item.summary_note));
    facts.replaceChildren(el(doc, "div", "item-part", "From the records"),
      ...item.facts.map((f) => el(doc, "div", f.includes("\n") ? "fact mono" : "fact", f)));
    claude.replaceChildren(...(item.claude ? [el(doc, "div", "item-part", "Claude suggests"), el(doc, "div", "said", item.claude)] : []),
      ...(item.claude_note ? [el(doc, "div", "dim", item.claude_note)] : []));
    const pressed = (label, go) => {
      const b = el(doc, "button", "", label);
      b.type = "button";
      b.addEventListener("click", (e) => { if (e.isTrusted) go(); }); // ★ only a real click
      return b;
    };
    const button = (label, name, args) => pressed(label, () => act(name, args));
    const made = [...item.options.map((o) => button(o, "answer", { id: item.id, text: o })),
      ...item.buttons.map((b) => button(b.label, b.name, b.args)),
      ...(item.confirm ? choiceButtons(item.confirm.panel, item.confirm.choices) : []) // ★ exactly the check-in's choices
        .map((c) => pressed(c.label, () => confirm(item.confirm.id, c.value)))];
    choices.replaceChildren(...made);
    v.controls = [...made, ...v.fixed];
    for (const c of v.controls) c.disabled = !enabled;
  }

  return {
    update(items) { // the server's list, in its order
      const ids = new Set(items.map((i) => i.id));
      for (const [id, v] of [...open]) {
        if (ids.has(id)) continue;
        v.node.remove();
        open.delete(id);
      }
      const had = [...open.keys()].join();
      for (const i of items) {
        if (!open.has(i.id)) open.set(i.id, build(i));
        fill(open.get(i.id), i);
      }
      const order = items.map((i) => i.id);
      if (had === order.join()) return;
      const typing = doc.activeElement;
      box.append(...order.map((id) => open.get(id).node)); // moves what's there, builds nothing again
      for (const id of order) if (open.get(id).fixed.includes(typing)) typing.focus();
    },
    setEnabled(on) {
      enabled = on;
      for (const v of open.values()) for (const c of v.controls) c.disabled = !on;
    },
    count: () => open.size,
  };
}

// "Answered without you": the question, the answer, what it rests on, and Correct this.
export function createAnswered(doc, box, { act, openNote }) {
  const rows = new Map();
  let enabled = false;

  function link(text, ref) {
    if (!ref) return el(doc, "div", "dim", text);
    const b = el(doc, "button", "linkish", text);
    b.type = "button";
    b.addEventListener("click", () => openNote(ref));
    return b;
  }

  function build(a) {
    const node = el(doc, "div", "answered");
    node.append(el(doc, "div", "item-kind", a.label), el(doc, "div", "fact", a.question), el(doc, "div", "said", a.answer),
      link(a.basis, a.ref));
    const controls = [];
    if (a.corrected) node.append(link(a.corrected, a.corrected_ref));
    else {
      const show = el(doc, "button", "btn", "Correct this");
      show.type = "button";
      const f = form(doc, { label: "Correct", hint: "What the answer should have been", submit: (text) => act("correct", { id: a.id, text }) });
      f.row.hidden = true;
      show.addEventListener("click", () => {
        show.hidden = true;
        f.row.hidden = false;
        f.controls[0].focus();
      });
      node.append(show, f.row);
      controls.push(show, ...f.controls);
    }
    for (const c of controls) c.disabled = !enabled;
    return { node, controls, shown: JSON.stringify(a) };
  }

  return {
    update(list) {
      let changed = list.length !== rows.size;
      const next = list.map((a) => {
        const was = rows.get(a.id);
        if (was && was.shown === JSON.stringify(a)) return [a.id, was];
        changed = true;
        return [a.id, build(a)];
      });
      if (!changed) return;
      rows.clear();
      for (const [id, v] of next) rows.set(id, v);
      box.replaceChildren(...next.map(([, v]) => v.node));
    },
    setEnabled(on) {
      enabled = on;
      for (const v of rows.values()) for (const c of v.controls) c.disabled = !on;
    },
    count: () => rows.size,
  };
}
