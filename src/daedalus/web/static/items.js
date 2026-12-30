// What waits for Mohamed, and what was answered without him, as the bodies of the Decisions panel's cards. Since commit 23d an open
// card says, in plain words: why he's asked, what was checked, the options side by side (commit 25c), and who waits. What he writes under
// them is a question, which gets an answer there, or his own answer. The server sends every word and every button, and it's all text
// here. ★ A button carries its item's id, never its place. A body is changed in place, so what he types stays.
import { carefulButton } from "./careful.js";
import { compare } from "./compare.js";
import { button, el, grow } from "./dom.js";
import { choiceButtons } from "./runs.js";

// One field and its button: the words go with the server's id, on a real click or Enter only.
function form(doc, { label, hint, submit }) {
  const row = el(doc, "form", "own");
  const input = el(doc, "textarea");
  const ok = el(doc, "button", "btn", label);
  input.rows = 1;
  input.setAttribute("aria-label", hint);
  input.placeholder = hint;
  const go = (e) => {
    const text = input.value.trim();
    if (e.isTrusted && text) submit(text);
  };
  input.addEventListener("input", () => grow(input));
  input.addEventListener("keydown", (e) => { // Shift+Enter is a new line
    if (e.key !== "Enter" || e.shiftKey || e.isComposing) return;
    e.preventDefault();
    if (!ok.disabled) go(e);
  });
  row.append(input, ok);
  row.addEventListener("submit", (e) => {
    e.preventDefault();
    go(e);
  });
  const clear = () => {
    input.value = "";
    grow(input);
  };
  return { row, ok, clear, controls: [input, ok] };
}

// act(name, args, item): a command of Mohamed's, through the server. confirm(id, answer): his answer to a check-in.
export function createItems(doc, act, confirm = () => {}, openPlan = null, openItem = null, openNote = null) {
  const open = new Map(); // id -> {body, parts, fixed, controls, shown, busy}
  let enabled = false;

  function build(item) {
    const body = el(doc, "div", "item");
    const parts = { says: el(doc, "div", "item-says"), claude: el(doc, "div", "item-claude"), choices: el(doc, "div", "opts"), talk: el(doc, "div", "item-talk"), wait: el(doc, "p", "dim item-wait"),
      next: el(doc, "div", "item-next"), told: el(doc, "div", "item-told"), more: el(doc, "details", "more"), records: el(doc, "div") };
    parts.talk.setAttribute("role", "log");
    const own = item.field ? form(doc, { label: item.words.send, hint: item.field, submit: (text) => go(item.id, () => act("about", { id: item.id, text }, item.id), item.words.moment) }) : null;
    parts.more.append(el(doc, "summary", "", item.words.more), parts.records);
    const link = openPlan && item.plan ? button(doc, item.plan_text, "linkish", () => openPlan(item.plan)) : null;
    body.append(parts.says, parts.claude, parts.choices, parts.talk, ...(own ? [own.row] : []), parts.wait, parts.next, parts.told, parts.more, ...(link ? [link] : []));
    return { body, own, link, resume: "", parts, fixed: own ? own.controls : [], controls: [], shown: "", busy: false };
  }

  const able = (v) => { for (const c of v.controls) c.disabled = !enabled || v.busy; };

  function go(id, run, moment = "") { // one answer at a time: the buttons wait until the server has said how it went
    const v = open.get(id);
    v.busy = true;
    v.parts.told.textContent = moment;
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

  function fill(v, item) {
    const text = JSON.stringify(item);
    if (text === v.shown) return;
    v.shown = text;
    v.busy = false;
    v.parts.told.textContent = "";
    const { says, claude, choices, wait } = v.parts;
    const checks = el(doc, "ul", "checks");
    checks.append(...item.checks.map((c) => el(doc, "li", c.ok ? "ok" : "warn", c.text)));
    says.replaceChildren(el(doc, "p", "why", item.why), ...(item.made ? [el(doc, "p", "dim small", item.made)] : []), ...(item.checks.length ? [checks] : []), ...(item.same ? [el(doc, "p", "same", item.same)] : []));
    details(v, item);
    wait.textContent = item.wait;
    wait.hidden = !item.wait;
    claude.replaceChildren(...(item.claude ? [el(doc, "h4", "", item.words.claude), el(doc, "div", "said", item.claude)] : []),
      ...(item.claude_note ? [el(doc, "div", "dim", item.claude_note)] : []));
    const after = item.after || {};
    v.resume = after.resume || "";
    const lead = after.open === "plan" ? openPlan && (() => openPlan(item.plan)) : after.open && openItem && (() => openItem(after.open));
    if (v.link) v.link.hidden = after.open === "plan"; // it's the button beside what's still needed
    v.parts.next.replaceChildren(...[after.text].filter(Boolean).map((t) => el(doc, "div", "dim", t)),
      ...(lead ? [button(doc, after.button, "linkish", lead)] : []));
    const press = (label, name, args, cls = "btn") => carefulButton(doc, label, cls, () => go(item.id, () => act(name, args, item.id)));
    const picks = [];
    const options = compare(doc, item, item.words, (o) => { // ★ his choice lets the plan go on too, when this was all it waited for
      picks.push(press(item.words.choose, o.do === "answer" && v.resume ? "answer_resume" : o.do, o.args, o.why ? "btn go" : "btn"));
      picks.at(-1).setAttribute("aria-label", `${item.words.choose}: ${o.name}`);
      return picks.at(-1);
    }, openNote);
    const made = [...item.buttons.map((b) => press(b.label, b.name, b.args)),
      ...(item.confirm ? choiceButtons(item.confirm.panel, item.confirm.choices) : []) // ★ exactly the check-in's choices
        .map((c) => carefulButton(doc, c.label, "btn", () => confirm(item.confirm.id, c.value)))];
    if (made.length === 1 && !options.length) made[0].className = "btn go";
    const row = el(doc, "div", "choices");
    row.append(...made);
    choices.replaceChildren(...options, ...(made.length ? [row] : []));
    const talk = item.talk || { said: [], mine: false }; // ★ his words and its answer; the decision is still open
    const mine = talk.mine ? press(item.words.mine, "settle", { id: item.id }) : null;
    v.parts.talk.replaceChildren(...talk.said.map((t) => {
      const line = el(doc, "p", t.his ? "his" : "its");
      line.append(el(doc, "b", "", t.who), " ", el(doc, "span", "", t.text));
      return line;
    }), ...(mine ? [mine] : []));
    v.controls = [...picks, ...made, ...(mine ? [mine] : []), ...v.fixed];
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
      if (ok && v.own) v.own.clear();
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
export function createAdded(doc, { act, see = () => {} }) {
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
    // ★ What people see changed, and no agent can judge that (commit 26a): a running copy, on the Versions page where it can be closed too.
    const look = a.see ? carefulButton(doc, a.see.label, "btn", () => see(a.see.args)) : null;
    const controls = [look, out, got].filter(Boolean);
    for (const c of controls) c.disabled = !enabled;
    node.append(el(doc, "h4", "", a.title), el(doc, "div", "dim", a.note), ...(look ? [look, " "] : []), out, " ", got);
    return { node, controls, shown: JSON.stringify(a) };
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

// What went on another way without him (commit 25c). It needs nothing from him but having been seen.
function createWays(doc, { act }) {
  const body = el(doc, "div", "answered-list");
  let shown = "", ids = [], got = [], enabled = false;
  return {
    update(list, words) {
      if (JSON.stringify(list) !== shown) {
        shown = JSON.stringify(list);
        ids = list.map((a) => a.id);
        got = list.map((a) => gotIt(doc, words, act, `way:${a.id}`));
        for (const b of got) b.disabled = !enabled;
        body.replaceChildren(...list.map((a, i) => {
          const node = el(doc, "div", "answered");
          node.append(el(doc, "h4", "", a.title), el(doc, "div", "dim", a.note), got[i]);
          return node;
        }));
      }
      return list.length;
    },
    shown: () => ids.map((id) => `way:${id}`),
    setEnabled(on) {
      enabled = on;
      for (const b of got) b.disabled = !on;
    },
    body,
  };
}

// His switch at the bottom of Decisions (commit 25c). ★ Only his own change of it is sent.
export function createSwitch(doc, act) {
  const box = el(doc, "label", "his-switch"), name = el(doc, "span"), pick = el(doc, "select");
  let enabled = false;
  box.append(name, pick);
  pick.addEventListener("change", (e) => {
    if (e.isTrusted && enabled) act("ways", { value: pick.value });
  });
  return {
    box,
    update(w) {
      box.hidden = !w;
      if (!w) return;
      name.textContent = w.label;
      if (!pick.children.length) pick.append(...["handle", "ask"].map((v) => Object.assign(el(doc, "option", "", w[v]), { value: v })));
      pick.value = w.now;
    },
    setEnabled(on) {
      enabled = on;
      pick.disabled = !on;
    },
  };
}

// "Handled for you" (commit 24a): the answers given without him and what he kept, as one card, each row with "Got it" and one button
// for all of them. ★ That one sends the rows that are on the page as he presses it, never "all": what arrives a moment later stays.
export function createHandled(doc, { act, openNote, see }) {
  const answered = createAnswered(doc, { act, openNote });
  const kept = createKept(doc, { act, openNote });
  const added = createAdded(doc, { act, see });
  const ways = createWays(doc, { act });
  const body = el(doc, "div", "handled");
  let all = null, enabled = false, rows = 0;
  return {
    count: () => rows, // the strip's number is this one, so the two always say the same
    update(without, his) {
      const now = kept.update(his), n = rows = added.update(his.added || [], his) + ways.update(his.ways || [], his) + answered.update(without, his) + now.rest;
      if (!all) {
        all = carefulButton(doc, his.got_all, "btn", () => act("got_it", { what: [...added.shown(), ...ways.shown(), ...answered.shown(), ...kept.shown()] }));
        body.append(all, added.body, ways.body, answered.body, kept.body);
      }
      all.disabled = !enabled;
      return [...now.fresh, ...(n ? [{ id: "handled", small: his.small, title: n === 1 ? his.one : his.many.replace("{n}", n), body, last: true }] : [])];
    },
    setEnabled(on) {
      enabled = on;
      if (all) all.disabled = !on;
      added.setEnabled(on);
      ways.setEnabled(on);
      answered.setEnabled(on);
      kept.setEnabled(on);
    },
  };
}
