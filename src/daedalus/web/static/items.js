// What waits for Mohamed, and what was answered without him (commit 19b; the cards' layout is 20.0's), as the bodies of
// the Decisions panel's cards. ★ An open card always shows the orchestrator's summary and the server's facts, each
// labelled, and says how many lines of the facts it isn't showing. The server sends every word and every button, and it's
// all text here. ★ A button carries its item's id, never its place. A body is changed in place, so what he types stays.
import { carefulButton } from "./careful.js";
import { button, el, grow } from "./dom.js";
import { choiceButtons } from "./runs.js";

const ONE_LINE = 80; // a longer answer is read in the field before it's sent

// One field and its button: the words go with the server's id, on a real click or Enter only. `only`: a second way to send it.
function form(doc, { label, hint, submit, only = null }) {
  const row = el(doc, "form", "own");
  const input = el(doc, "textarea");
  const ok = el(doc, "button", "btn", label);
  input.rows = 1;
  input.setAttribute("aria-label", hint);
  input.placeholder = hint;
  const go = (e, run) => {
    const text = input.value.trim();
    if (e.isTrusted && text) run(text);
  };
  input.addEventListener("input", () => grow(input));
  input.addEventListener("keydown", (e) => { // Shift+Enter is a new line
    if (e.key !== "Enter" || e.shiftKey || e.isComposing) return;
    e.preventDefault();
    if (!ok.disabled) go(e, submit);
  });
  row.append(input, ok);
  row.addEventListener("submit", (e) => {
    e.preventDefault();
    go(e, submit);
  });
  const second = only ? button(doc, "", "btn", (e) => go(e, only)) : null;
  if (second) row.append(second);
  const put = (text) => {
    input.value = text;
    grow(input);
    input.focus();
  };
  return { row, ok, second, put, controls: [input, ok, ...(second ? [second] : [])] };
}

// act(name, args, item): a command of Mohamed's, through the server. confirm(id, answer): his answer to a check-in.
export function createItems(doc, act, confirm = () => {}, openPlan = null, openItem = null) {
  const open = new Map(); // id -> {body, parts, fixed, controls, shown, all, busy}
  let enabled = false;

  function build(item) {
    const body = el(doc, "div", "item");
    const says = el(doc, "div", "item-says");
    const facts = el(doc, "div", "item-facts");
    const claude = el(doc, "div", "item-claude");
    const choices = el(doc, "div", "choices");
    const told = el(doc, "div", "item-told");
    body.append(says, facts, claude, choices);
    const send = (name) => (text) => go(item.id, () => act(name, { id: item.id, text }, item.id));
    const next = el(doc, "div", "item-next");
    const own = item.field ? form(doc, { label: "Send", hint: "Or write your own answer", only: send("answer"),
      submit: (text) => send(open.get(item.id).resume ? "answer_resume" : "answer")(text) }) : null;
    if (own) body.append(own.row);
    body.append(next);
    body.append(told);
    const link = openPlan && item.plan ? button(doc, item.plan_text, "linkish", () => openPlan(item.plan)) : null;
    if (link) body.append(link);
    return { body, own, link, resume: "", parts: { says, facts, claude, choices, next, told }, fixed: own ? own.controls : [], controls: [], shown: "", all: false, busy: false };
  }

  const able = (v) => { for (const c of v.controls) c.disabled = !enabled || v.busy; };

  function go(id, run) { // one answer at a time: the buttons wait until the server has said how it went
    const v = open.get(id);
    v.busy = true;
    v.parts.told.textContent = "";
    able(v);
    run();
  }

  function showFacts(v, item) {
    const whole = v.all || !item.more;
    const lines = (whole ? item.facts : item.short).map((f) => el(doc, "li", f.includes("\n") ? "fact mono" : "fact", f));
    const list = el(doc, "ul", "facts");
    list.append(...lines);
    v.parts.facts.replaceChildren(el(doc, "h4", "", "From the records"), list, ...(whole ? [] : [button(doc, item.more, "linkish", () => { // ★ how many
      v.all = true;
      showFacts(v, item);
    })]));
  }

  function fill(v, item) {
    const text = JSON.stringify(item);
    if (text === v.shown) return;
    v.shown = text;
    v.busy = false;
    const { says, claude, choices } = v.parts;
    says.replaceChildren(el(doc, "h4", "", "Orchestrator's summary"),
      el(doc, "div", item.summary ? "said" : "dim", item.summary || item.summary_note));
    showFacts(v, item);
    claude.replaceChildren(...(item.claude ? [el(doc, "h4", "", "Claude suggests"), el(doc, "div", "said", item.claude)] : []),
      ...(item.claude_note ? [el(doc, "div", "dim", item.claude_note)] : []));
    const after = item.after || {};
    v.resume = after.resume || "";
    if (v.own) {
      v.own.ok.textContent = v.resume ? after.both : "Send";
      v.own.second.textContent = after.only || "";
      v.own.second.hidden = !v.resume;
    }
    const lead = after.open === "plan" ? openPlan && (() => openPlan(item.plan)) : after.open && openItem && (() => openItem(after.open));
    if (v.link) v.link.hidden = after.open === "plan"; // it's the button beside what's still needed
    v.parts.next.replaceChildren(...[item.saved_as, after.text].filter(Boolean).map((t) => el(doc, "div", "dim", t)),
      ...(lead ? [button(doc, after.button, "linkish", lead)] : []));
    const press = (label, name, args) => carefulButton(doc, label, "btn", () => {
      // ★ He sees exactly what will be saved: an answer of more than one line, and one that also starts the plan, go to the field first.
      if (name === "answer" && v.own && (v.resume || args.text.includes("\n") || args.text.length > ONE_LINE)) v.own.put(args.text);
      else go(item.id, () => act(name, args, item.id));
    });
    const made = [...item.options.map((o) => press(o, "answer", { id: item.id, text: o })),
      ...item.buttons.map((b) => press(b.label, b.name, b.args)),
      ...(item.confirm ? choiceButtons(item.confirm.panel, item.confirm.choices) : []) // ★ exactly the check-in's choices
        .map((c) => carefulButton(doc, c.label, "btn", () => confirm(item.confirm.id, c.value)))];
    if (made.length) made[0].className = "btn go";
    choices.replaceChildren(...made);
    v.controls = [...made, ...v.fixed];
    able(v);
  }

  return {
    update(items) { // the server's list, in its order: the cards for the panel
      const ids = new Set(items.map((i) => i.id));
      for (const id of [...open.keys()]) if (!ids.has(id)) open.delete(id);
      return items.map((i) => {
        if (!open.has(i.id)) open.set(i.id, build(i));
        fill(open.get(i.id), i);
        return { id: i.id, small: i.source ? `${i.label}. ${i.source}` : i.label, title: i.heading, body: open.get(i.id).body };
      });
    },
    wait(id) { // it was answered somewhere else on the page: his answer is on its way
      const v = open.get(id);
      if (!v) return;
      v.busy = true;
      able(v);
    },
    done(id, ok, text) { // how his answer went. A refusal is on the card it was for.
      const v = open.get(id);
      if (!v) return false;
      v.busy = false;
      v.parts.told.textContent = ok ? "" : text;
      able(v);
      return true;
    },
    setEnabled(on) {
      enabled = on;
      for (const v of open.values()) able(v);
    },
  };
}

// "Answered without you": the question, the answer, what it rests on, and Correct this. The panel's last card.
export function createAnswered(doc, { act, openNote }) {
  const body = el(doc, "div", "answered-list");
  const rows = new Map();
  let enabled = false;
  const link = (text, ref) => (ref ? button(doc, text, "linkish", () => openNote(ref)) : el(doc, "div", "dim", text));

  function build(a) {
    const node = el(doc, "div", "answered");
    node.append(el(doc, "h4", "", a.question), el(doc, "div", "said", a.answer), link(a.basis, a.ref));
    const controls = [];
    if (a.corrected) node.append(link(a.corrected, a.corrected_ref));
    else {
      const f = form(doc, { label: "Correct", hint: "What the answer should have been", submit: (text) => act("correct", { id: a.id, text }) });
      const show = button(doc, "Correct this", "btn", () => {
        show.hidden = true;
        f.row.hidden = false;
        f.controls[0].focus();
      });
      f.row.hidden = true;
      node.append(show, f.row);
      controls.push(show, ...f.controls);
    }
    for (const c of controls) c.disabled = !enabled;
    return { node, controls, shown: JSON.stringify(a) };
  }

  return {
    update(list) { // the panel's card for them, or nothing
      const next = list.map((a) => {
        const was = rows.get(a.id);
        return [a.id, was && was.shown === JSON.stringify(a) ? was : build(a)];
      });
      rows.clear();
      for (const [id, v] of next) rows.set(id, v);
      const nodes = next.map(([, v]) => v.node);
      if (nodes.length !== body.children.length || nodes.some((n, i) => n !== body.children[i])) body.replaceChildren(...nodes);
      return list.length ? [{ id: "answered", small: "For you to skim", title: `Answered without you (${list.length})`, body, last: true }] : [];
    },
    setEnabled(on) {
      enabled = on;
      for (const v of rows.values()) for (const c of v.controls) c.disabled = !on;
    },
    body,
  };
}

// The lessons and practices he kept that agents proposed (commit 23.0), each with Take it back. One he kept just now is a card of its
// own, so he can change his mind where he made it up; the rest are one card to skim.
export function createKept(doc, { act, openNote }) {
  const body = el(doc, "div", "answered-list");
  const rows = new Map();
  let enabled = false;

  function build(k) {
    const node = el(doc, "div", "answered");
    const back = carefulButton(doc, k.button, "btn", () => {
      back.disabled = true;
      act("takeback", { ref: k.ref });
    });
    back.disabled = !enabled;
    node.append(el(doc, "h4", "", k.title), el(doc, "div", "dim", k.note), button(doc, k.open, "linkish", () => openNote(k.ref)), " ", back);
    return { node, back, shown: JSON.stringify(k) };
  }

  return {
    update(kept) {
      const next = kept.rows.map((k) => {
        const was = rows.get(k.ref);
        return [k, was && was.shown === JSON.stringify(k) ? was : build(k)];
      });
      rows.clear();
      for (const [k, v] of next) rows.set(k.ref, v);
      const rest = next.filter(([k]) => !k.fresh).map(([, v]) => v.node);
      if (rest.length !== body.children.length || rest.some((n, i) => n !== body.children[i])) body.replaceChildren(...rest);
      return [...next.filter(([k]) => k.fresh).map(([k, v]) => ({ id: `kept-${k.ref}`, small: kept.fresh, title: k.title, body: v.node, last: true })),
        ...(rest.length ? [{ id: "kept", small: kept.small, title: kept.heading, body, last: true }] : [])];
    },
    setEnabled(on) {
      enabled = on;
      for (const v of rows.values()) v.back.disabled = !on;
    },
  };
}
