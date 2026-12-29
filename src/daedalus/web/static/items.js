// What waits for Mohamed, and what was answered without him, as the bodies of the Decisions panel's cards. Since commit 23d an open
// card says, in plain words: why he's asked, what was checked, the options with what each is good for and what it costs, and
// who waits. Everything from the records is one press away. The server sends every word and every button, and it's all text
// here. ★ A button carries its item's id, never its place. A body is changed in place, so what he types stays.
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
    if (e.isTrusted && text) run(text, input.value);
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
export function createItems(doc, act, confirm = () => {}, openPlan = null, openItem = null, openNote = null) {
  const open = new Map(); // id -> {body, parts, fixed, controls, shown, busy}
  let enabled = false;

  function build(item) {
    const body = el(doc, "div", "item");
    const parts = { says: el(doc, "div", "item-says"), claude: el(doc, "div", "item-claude"), choices: el(doc, "div", "opts"), wait: el(doc, "p", "dim item-wait"),
      next: el(doc, "div", "item-next"), told: el(doc, "div", "item-told"), more: el(doc, "details", "more"), records: el(doc, "div") };
    const send = (name) => (text) => go(item.id, () => act(name, { id: item.id, text }, item.id));
    const other = item.own; // his words go somewhere else than into an answer: to Claude, for a plan
    const own = item.field ? form(doc, { label: item.words.send, hint: item.field, only: other ? null : send("answer"),
      submit: (text, typed) => (other ? go(item.id, () => act(other.do, { ...other.args, text: typed }, item.id)) // to the letter
        : send(open.get(item.id).resume ? "answer_resume" : "answer")(text)) }) : null;
    parts.more.append(el(doc, "summary", "", item.words.more), parts.records);
    const link = openPlan && item.plan ? button(doc, item.plan_text, "linkish", () => openPlan(item.plan)) : null;
    body.append(parts.says, parts.claude, parts.choices, ...(own ? [own.row] : []), parts.wait, parts.next, parts.told, parts.more, ...(link ? [link] : []));
    return { body, own, link, resume: "", parts, fixed: own ? own.controls : [], controls: [], shown: "", busy: false };
  }

  const able = (v) => { for (const c of v.controls) c.disabled = !enabled || v.busy; };

  function go(id, run) { // one answer at a time: the buttons wait until the server has said how it went
    const v = open.get(id);
    v.busy = true;
    v.parts.told.textContent = "";
    able(v);
    run();
  }

  function details(v, item) { // ★ whole, and never opened or closed by an update
    const lines = (m) => {
      const list = el(doc, "ul", "facts");
      list.append(...m.lines.map((f) => el(doc, "li", f.includes("\n") ? "fact mono" : "fact", f)));
      return [el(doc, "h4", "", m.title), list];
    };
    v.parts.records.replaceChildren(...item.more.flatMap(lines));
    v.parts.more.hidden = !item.more.length;
  }

  // One option: its name, what's good about it, what it costs, and why it's suggested. The whole of it is the button.
  function option(o, item, press) {
    const b = press("", o.do, o.args);
    b.className = "opt";
    b.append(el(doc, "b", "", o.name), ...(o.why ? [el(doc, "em", "", item.words.suggested)] : []), ...(o.good ? [el(doc, "span", "", o.good)] : []),
      ...(o.but ? [el(doc, "span", "dim", `${item.words.but} ${o.but}`)] : []), ...(o.why ? [el(doc, "span", "dim", `${item.words.why} ${o.why}`)] : []));
    b.setAttribute("aria-label", [o.name, o.why && item.words.suggested, o.good, o.but && `${item.words.but} ${o.but}`, o.why && `${item.words.why} ${o.why}`].filter(Boolean).join(". "));
    return o.why && o.ref && openNote ? [b, button(doc, item.words.open, "linkish basis", () => openNote(o.ref))] : [b]; // what it rests on, for him to check
  }

  function fill(v, item) {
    const text = JSON.stringify(item);
    if (text === v.shown) return;
    v.shown = text;
    v.busy = false;
    const { says, claude, choices, wait } = v.parts;
    const checks = el(doc, "ul", "checks");
    checks.append(...item.checks.map((c) => el(doc, "li", c.ok ? "ok" : "warn", c.text)));
    says.replaceChildren(el(doc, "p", "why", item.why), ...(item.made ? [el(doc, "p", "dim small", item.made)] : []), ...(item.checks.length ? [checks] : []));
    details(v, item);
    wait.textContent = item.wait;
    wait.hidden = !item.wait;
    claude.replaceChildren(...(item.claude ? [el(doc, "h4", "", item.words.claude), el(doc, "div", "said", item.claude)] : []),
      ...(item.claude_note ? [el(doc, "div", "dim", item.claude_note)] : []));
    const after = item.after || {};
    v.resume = after.resume || "";
    if (v.own) {
      v.own.ok.textContent = v.resume ? after.both : item.words.send;
      if (v.own.second) {
        v.own.second.textContent = after.only || "";
        v.own.second.hidden = !v.resume;
      }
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
    const options = item.options.flatMap((o) => option(o, item, press));
    const made = [...item.buttons.map((b) => press(b.label, b.name, b.args)),
      ...(item.confirm ? choiceButtons(item.confirm.panel, item.confirm.choices) : []) // ★ exactly the check-in's choices
        .map((c) => carefulButton(doc, c.label, "btn", () => confirm(item.confirm.id, c.value)))];
    if (made.length && !options.length) made[0].className = "btn go";
    const row = el(doc, "div", "choices");
    row.append(...made);
    choices.replaceChildren(...options, ...(made.length ? [row] : []));
    v.controls = [...options.filter((b) => b.className === "opt"), ...made, ...v.fixed];
    able(v);
  }

  return {
    update(items) { // the server's list, in its order: the cards for the panel
      const ids = new Set(items.map((i) => i.id));
      for (const id of [...open.keys()]) if (!ids.has(id)) open.delete(id);
      return items.map((i) => {
        if (!open.has(i.id)) open.set(i.id, build(i));
        fill(open.get(i.id), i);
        return { id: i.id, small: i.label, title: i.heading, body: open.get(i.id).body };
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

// ★ "Got it" (commit 24a): it clears one row of "Handled for you" for good. The row's name goes to the server, which looks again.
const gotIt = (doc, words, act, what) => carefulButton(doc, words.got_it, "btn", () => act("got_it", { what: [what] }));

// "Answered without you": the question, the answer, what it rests on, and Correct this. `words`: the server's for "Got it",
// on "Handled for you" only: a plan's page keeps every answer it was given.
export function createAnswered(doc, { act, openNote }) {
  const body = el(doc, "div", "answered-list");
  const rows = new Map();
  let enabled = false;
  const link = (text, ref) => (ref ? button(doc, text, "linkish", () => openNote(ref)) : el(doc, "div", "dim", text));

  function build(a, words) {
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
    if (words) {
      controls.push(gotIt(doc, words, act, `answer:${a.id}`));
      node.append(" ", controls.at(-1));
    }
    for (const c of controls) c.disabled = !enabled;
    return { node, controls, shown: JSON.stringify(a) };
  }

  return {
    update(list, words = null) { // how many there are
      const next = list.map((a) => {
        const was = rows.get(a.id);
        return [a.id, was && was.shown === JSON.stringify(a) ? was : build(a, words)];
      });
      rows.clear();
      for (const [id, v] of next) rows.set(id, v);
      const nodes = next.map(([, v]) => v.node);
      if (nodes.length !== body.children.length || nodes.some((n, i) => n !== body.children[i])) body.replaceChildren(...nodes);
      return list.length;
    },
    shown: () => [...rows.keys()].map((id) => `answer:${id}`),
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

  function build(k, words) {
    const node = el(doc, "div", "answered");
    const back = carefulButton(doc, k.button, "btn", () => {
      back.disabled = true;
      act("takeback", { ref: k.ref });
    });
    const got = gotIt(doc, words, act, `kept:${k.ref}`);
    for (const c of [back, got]) c.disabled = !enabled;
    node.append(el(doc, "h4", "", k.title), el(doc, "div", "dim", k.note), button(doc, k.open, "linkish", () => openNote(k.ref)), " ", back, " ", got);
    return { node, controls: [back, got], fresh: k.fresh, shown: JSON.stringify(k) };
  }

  return {
    update(kept) {
      const next = kept.rows.map((k) => {
        const was = rows.get(k.ref);
        return [k, was && was.shown === JSON.stringify(k) ? was : build(k, kept)];
      });
      rows.clear();
      for (const [k, v] of next) rows.set(k.ref, v);
      const rest = next.filter(([k]) => !k.fresh).map(([, v]) => v.node);
      if (rest.length !== body.children.length || rest.some((n, i) => n !== body.children[i])) body.replaceChildren(...rest);
      return { rest: rest.length, fresh: next.filter(([k]) => k.fresh).map(([k, v]) => ({ id: `kept-${k.ref}`, small: kept.fresh, title: k.title, body: v.node, last: true })) };
    },
    shown: () => [...rows].filter(([, v]) => !v.fresh).map(([ref]) => `kept:${ref}`),
    setEnabled(on) {
      enabled = on;
      for (const v of rows.values()) for (const c of v.controls) c.disabled = !on;
    },
    body,
  };
}

// What went into the project on his standing instruction (commit 25a), each with Take it out. ★ It says so until he has seen it.
export function createAdded(doc, { act }) {
  const body = el(doc, "div", "answered-list");
  const rows = new Map();
  let enabled = false;
  function build(a, words) {
    const node = el(doc, "div", "answered");
    const out = carefulButton(doc, a.button, "btn", () => {
      out.disabled = true;
      act("take_out", { id: a.id });
    });
    const got = gotIt(doc, words, act, `added:${a.id}`);
    for (const c of [out, got]) c.disabled = !enabled;
    node.append(el(doc, "h4", "", a.title), el(doc, "div", "dim", a.note), out, " ", got);
    return { node, controls: [out, got], shown: JSON.stringify(a) };
  }
  return {
    update(list, words) {
      const next = list.map((a) => [a.id, rows.get(a.id)?.shown === JSON.stringify(a) ? rows.get(a.id) : build(a, words)]);
      rows.clear();
      for (const [id, v] of next) rows.set(id, v);
      const nodes = next.map(([, v]) => v.node);
      if (nodes.length !== body.children.length || nodes.some((n, i) => n !== body.children[i])) body.replaceChildren(...nodes);
      return list.length;
    },
    shown: () => [...rows.keys()].map((id) => `added:${id}`),
    setEnabled(on) {
      enabled = on;
      for (const v of rows.values()) for (const c of v.controls) c.disabled = !on;
    },
    body,
  };
}

// "Handled for you" (commit 24a): the answers given without him and what he kept, as one card, each row with "Got it" and one button
// for all of them. ★ That one sends the rows that are on the page as he presses it, never "all": what arrives a moment later stays.
export function createHandled(doc, { act, openNote }) {
  const answered = createAnswered(doc, { act, openNote });
  const kept = createKept(doc, { act, openNote });
  const added = createAdded(doc, { act });
  const body = el(doc, "div", "handled");
  let all = null, enabled = false;
  return {
    update(without, his) {
      const now = kept.update(his), n = added.update(his.added || [], his) + answered.update(without, his) + now.rest;
      if (!all) {
        all = carefulButton(doc, his.got_all, "btn", () => act("got_it", { what: [...added.shown(), ...answered.shown(), ...kept.shown()] }));
        body.append(all, added.body, answered.body, kept.body);
      }
      all.disabled = !enabled;
      return [...now.fresh, ...(n ? [{ id: "handled", small: his.small, title: n === 1 ? his.one : his.many.replace("{n}", n), body, last: true }] : [])];
    },
    setEnabled(on) {
      enabled = on;
      if (all) all.disabled = !on;
      added.setEnabled(on);
      answered.setEnabled(on);
      kept.setEnabled(on);
    },
  };
}
