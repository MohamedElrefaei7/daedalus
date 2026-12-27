// Asking for a plan, and the conversation it's planned in (commit 23f), at the top of the Plans page. ★ Everything shown is the server's, from
// its records: a reload builds the same panel again. His words go out exactly as he typed them.
import { carefulButton } from "./careful.js";
import { button, el, grow } from "./dom.js";

export function createTalk({ doc, act, go }) {
  const box = el(doc, "div");
  const form = el(doc, "form", "want");
  const input = el(doc, "textarea");
  const send = el(doc, "button", "btn go");
  const said = el(doc, "p", "acted");
  const panel = el(doc, "section", "talk");
  const title = el(doc, "h2");
  const why = el(doc, "p");
  const his = el(doc, "blockquote");
  const how = el(doc, "details", "how"); // open while they plan; once there's a plan, that comes first
  const heading = el(doc, "summary");
  const steps = el(doc, "ol");
  const now = el(doc, "p", "dim now");
  const row = el(doc, "div", "act-row");
  input.rows = 1;
  input.maxLength = 4000;
  send.type = "submit";
  now.setAttribute("role", "status");
  form.append(input, send);
  how.append(heading, steps);
  panel.append(title, why, his, how, now, row);
  box.append(form, said, panel);

  let can = { live: false };
  let shown = null;
  let working = null; // what he pressed, until it's answered
  let buttons = [];
  let words = {};

  function allow() {
    const planning = !!shown && shown.state === "planning";
    input.disabled = !can.live;
    send.disabled = !can.live || working !== null || planning || !input.value.trim(); // ★ one at a time; the server refuses a second as well
    for (const b of buttons) b.disabled = !can.live || working !== null;
  }

  function press(name, args) {
    if (!can.live || working !== null || !act(name, args)) return;
    working = name;
    said.textContent = "";
    allow();
  }

  input.addEventListener("input", () => {
    grow(input);
    allow();
  });
  input.addEventListener("keydown", (e) => {
    if (e.key !== "Enter" || e.shiftKey) return;
    e.preventDefault();
    if (!send.disabled) form.requestSubmit(send);
  });
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    if (e.isTrusted && !send.disabled) press("plan", { text: input.value });
  });

  function stepOf(s) {
    const li = el(doc, "li");
    li.append(el(doc, "b", "who", s.who));
    if (s.full) { // the full text is one press away
      const all = el(doc, "details", "what");
      all.append(el(doc, "summary", "", s.line), el(doc, "div", "code his", s.full));
      li.append(all);
    } else li.append(el(doc, "span", "what", s.line));
    return li;
  }

  function set(d, w) {
    words = w;
    input.placeholder = w.hint;
    input.setAttribute("aria-label", w.want);
    send.textContent = w.go;
    if (!d || !shown || d.id !== shown.id) steps.replaceChildren();
    if (d && (!shown || d.id !== shown.id || d.state !== shown.state)) how.open = d.state !== "done";
    const had = steps.children.length;
    const same = shown && d && JSON.stringify([shown.buttons, shown.plan, shown.state, shown.id]) === JSON.stringify([d.buttons, d.plan, d.state, d.id]);
    shown = d;
    panel.hidden = !d;
    if (d) {
      title.textContent = d.title;
      heading.textContent = words.how;
      heading.hidden = d.state !== "done";
      why.textContent = d.why;
      why.hidden = !d.why;
      his.textContent = d.words;
      steps.append(...d.steps.slice(had).map(stepOf)); // ★ only the new ones: what he opened stays open
      now.textContent = d.now;
      now.hidden = !d.now;
      if (!same) {
        buttons = d.buttons.map((b) => (b.name === "planning_stop" ? button : carefulButton)(doc, b.label, "btn", () => press(b.name, b.name === "planning_stop" ? {} : b.args)));
        row.replaceChildren(...(d.plan ? [button(doc, w.read, "btn go", () => go(`/plans/${d.plan}`))] : []),
          ...(d.state === "planning" ? [button(doc, w.watch, "btn", () => go("/"))] : []), ...buttons);
      }
    } else buttons = [];
    allow();
  }

  return {
    box,
    set,
    setEnabled(c) {
      can = c;
      if (!c.live) working = null; // its answer went to another tab
      allow();
    },
    done(name, ok, text) { // true: it was pressed here
      if (working !== name) return false;
      working = null;
      if (ok && name === "plan") {
        input.value = "";
        grow(input);
      }
      said.className = `acted ${ok ? "" : "warn"}`;
      said.textContent = ok && name === "plan" ? "" : text; // the panel says it
      allow();
      return true;
    },
  };
}
