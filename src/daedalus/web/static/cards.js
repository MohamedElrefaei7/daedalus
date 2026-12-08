// Action cards (commit 16a). DeepSeek prepared something that only Mohamed's click completes. ★ The heading and the
// facts are the server's words, written from the real command; DeepSeek's own note sits below, smaller, labelled.
// Everything is text (textContent): nothing here ever sets innerHTML. The page decides nothing either: Do it sends a
// card_response with the control's value, and the server checks it again.

// Do it is enabled only when the card's control is satisfied: the acceptance tick, or the branch name typed exactly.
export function canDo(control, { tick = false, typed = "" } = {}) {
  if (!control) return true;
  if (control.kind === "tick") return tick === true;
  if (control.kind === "typed") return typed.trim() === control.branch;
  return false;
}

// What a click sends: only from this tab, only for this card.
export function response(card, choice, { tick = false, typed = "" } = {}) {
  return { type: "card_response", id: card.id, choice, tick: tick === true, typed: String(typed) };
}

const LABELS = {
  done: "Done", failed: "Failed", cancelled: "Cancelled", expired: "Expired", stale: "Changed since suggested",
};

export function statusLabel(status) {
  return LABELS[status] || status;
}

// The card's DOM. `doc` is the page's document (a test passes a small fake). `send` is called with a card_response.
export function buildCard(doc, card, send) {
  const el = (tag, cls, text) => {
    const e = doc.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  };
  const box = el("div", "card open");
  box.dataset.card = card.id;
  const heading = el("div", "card-heading", card.heading);
  const facts = el("ul", "card-facts");
  for (const f of card.facts) facts.append(el("li", "", f));
  box.append(heading, facts);
  const state = { tick: false, typed: "" };
  const doIt = el("button", "card-do", "Do it");
  doIt.type = "button";
  const cancel = el("button", "card-cancel", "Cancel");
  cancel.type = "button";
  const refresh = () => {
    doIt.disabled = !canDo(card.control, state);
  };
  if (card.control && card.control.kind === "tick") {
    const label = el("label", "card-control");
    const box2 = doc.createElement("input");
    box2.type = "checkbox";
    box2.addEventListener("change", () => {
      state.tick = box2.checked === true;
      refresh();
    });
    label.append(box2, el("span", "", card.control.label));
    box.append(label);
  } else if (card.control && card.control.kind === "typed") {
    const label = el("label", "card-control");
    const input = doc.createElement("input");
    input.type = "text";
    input.autocomplete = "off";
    input.placeholder = card.control.branch;
    input.addEventListener("input", () => {
      state.typed = input.value;
      refresh();
    });
    label.append(el("span", "", card.control.label), input);
    box.append(label);
  }
  const buttons = el("div", "card-buttons");
  buttons.append(doIt, cancel);
  box.append(buttons);
  if (card.note) {
    const says = el("div", "card-says");
    says.append(el("span", "card-says-label", "DeepSeek says: "), el("span", "", card.note));
    box.append(says);
  }
  const result = el("div", "card-result");
  result.hidden = true;
  box.append(result);
  doIt.addEventListener("click", (e) => {
    if (!e.isTrusted || doIt.disabled) return; // ★ only a real click
    send(response(card, "do", state));
  });
  cancel.addEventListener("click", (e) => {
    if (!e.isTrusted) return;
    send(response(card, "cancel"));
  });
  refresh();
  return { box, doIt, cancel, result, state, refresh };
}
