// The open questions in the orchestrator's window (commit 18c): several agents may be waiting at once, so each is its
// own card in the Decisions panel, keyed by the server's id. ★ A box answers only its own question. Its words are the server's, as text.
import { early, guard } from "./careful.js";
import { choiceButtons } from "./runs.js";

function el(doc, tag, cls, text) {
  const e = doc.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

export function createQuestions(doc, send) {
  const open = new Map(); // id -> {box, controls}

  function add(m) {
    close(m.id);
    const box = el(doc, "div", "question");
    box.append(...m.facts.map((f) => el(doc, "div", f.includes("\n") ? "fact mono" : "fact", f)));
    const row = el(doc, "div", "choices");
    const controls = [];
    const button = (label, value) => {
      const b = el(doc, "button", "", label);
      b.type = "button";
      guard(b);
      b.addEventListener("click", (e) => { // ★ only a real click, and only for this box's question
        if (e.isTrusted && !early(b, e)) send({ type: "confirm_response", id: m.id, answer: value() });
      });
      controls.push(b);
      row.append(b);
    };
    if (m.choices.length) for (const c of choiceButtons(m.panel, m.choices)) button(c.label, () => c.value); // ★ exactly its choices
    else {
      const input = el(doc, "input");
      input.type = "text";
      controls.push(input);
      row.append(input);
      button("OK", () => input.value);
    }
    box.append(row);
    open.set(m.id, { box, controls, heading: m.heading });
    return box;
  }

  function close(id = null) { // null: every one
    for (const [key, v] of [...open]) {
      if (id !== null && key !== id) continue;
      v.box.remove();
      open.delete(key);
    }
  }

  return {
    add, close,
    list: () => [...open].map(([id, v]) => ({ id: `q-${id}`, small: "Waiting for your answer", title: v.heading, body: v.box })),
    count: () => open.size,
    setEnabled(on) { for (const v of open.values()) for (const c of v.controls) c.disabled = !on; },
  };
}
