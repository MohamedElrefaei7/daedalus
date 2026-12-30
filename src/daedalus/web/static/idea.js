// His idea (commit 26c), the first card on the Plans page: his own words, what he decided otherwise since beside the line, and what's still open.
// ★ It's his text, shown as text and sent back to the letter. Every other word here is the server's, and nothing asks him anything by itself.
import { carefulButton } from "./careful.js";
import { button, el, grow } from "./dom.js";

const flat = (t) => t.replace(/\s+/g, " ").trim();

// ★ Where each remark stands: after the line of his text that its words end in. Pure: [{text} | {beside}], and the texts together are his, to the letter.
export function pieces(text, beside) {
  const at = beside.map((b) => {
    const words = flat(b.line).split(" ").map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&").replace(/['’‘]/g, "['’‘]").replace(/["“”]/g, "[\"“”]"));
    const m = words[0] ? new RegExp(words.join("\\s+"), "i").exec(text) : null;
    if (!m) return { b, end: text.length };
    const end = text.indexOf("\n", m.index + m[0].length);
    return { b, end: end < 0 ? text.length : end + 1 };
  }).sort((x, y) => x.end - y.end);
  const out = [];
  let from = 0;
  for (const { b, end } of at) {
    if (end > from) out.push({ text: text.slice(from, end) });
    out.push({ beside: b });
    from = end;
  }
  if (from < text.length) out.push({ text: text.slice(from) });
  return out;
}

export function createIdea({ doc, act, api, openNote, later = (fn) => setTimeout(fn, 0) }) {
  const box = el(doc, "section", "idea");
  const title = el(doc, "h2"), wrong = el(doc, "p", "warn"), body = el(doc, "div", "idea-text"), state = el(doc, "div", "act-row");
  const said = el(doc, "p", "acted"), row = el(doc, "div", "act-row"), form = el(doc, "form", "idea-edit");
  const open = el(doc, "details", "idea-open"), openTitle = el(doc, "summary"), openList = el(doc, "ul", "lines"), quiet = el(doc, "p", "dim small");
  const before = el(doc, "details", "idea-before"), beforeTitle = el(doc, "summary"), beforeList = el(doc, "ul", "lines");
  said.setAttribute("aria-live", "polite");
  state.setAttribute("role", "status");
  open.append(openTitle, quiet, openList);
  before.append(beforeTitle, beforeList);
  box.append(title, wrong, body, row, form, said, state, open, before);
  form.hidden = true;
  box.hidden = true;

  let can = { live: false };
  let d = null;
  let sig = "";
  let whole = false; // he asked for all of it
  let edit = null; // {input, was, shown, text}: what he's changing, from which text
  let answering = null; // the point he's answering
  let working = null;
  const typed = new Map(); // answers he began
  let controls = [];

  const allow = () => { for (const [b, ok] of controls) b.disabled = !can.live || working !== null || !ok(); };
  const press = (label, cls, ok, name, args) => {
    const b = carefulButton(doc, label, cls, () => {
      if (b.disabled || !act(name, args())) return;
      working = name;
      said.className = "acted dim";
      said.textContent = d.words.working;
      allow();
    });
    controls.push([b, ok]);
    return b;
  };

  function editing() {
    const input = el(doc, "textarea", "field");
    input.value = d.text;
    input.maxLength = d.most;
    input.rows = 12;
    input.setAttribute("aria-label", d.words.title);
    edit = { input, was: d.sha, shown: input.value, text: d.text };
    input.addEventListener("input", allow);
    draw();
    later(() => input.focus());
  }
  // ★ what a text box makes of his line ends isn't a change of his
  const now = () => (edit.input.value === edit.shown ? edit.text : edit.input.value);

  function point(o) {
    const li = el(doc, "li");
    li.append(el(doc, "div", "", o.question), ...(o.line ? [el(doc, "small", "dim", `${d.words.from} “${flat(o.line)}”`)] : []));
    if (answering === o.id) {
      const f = el(doc, "textarea", "field");
      f.rows = 1;
      f.value = typed.get(o.id) || "";
      f.placeholder = d.words.answer_hint;
      f.setAttribute("aria-label", `${d.words.answer_hint}: ${o.question}`);
      f.addEventListener("input", () => { typed.set(o.id, f.value); grow(f); allow(); });
      const r = el(doc, "div", "act-row");
      r.append(press(d.words.settle, "btn go", () => !!f.value.trim(), "idea_answer", () => ({ id: o.id, text: f.value })),
        button(doc, d.words.cancel, "btn", () => { answering = null; draw(); }));
      li.append(f, r);
      later(() => f.focus());
    } else li.append(button(doc, d.words.answer, "linkish", () => { answering = o.id; draw(); }));
    return li;
  }

  function draw() {
    const w = d.words;
    const long = d.text.length > 500 || d.text.split("\n").length > 6 || d.beside.length > 0;
    controls = [];
    box.hidden = false;
    title.textContent = w.title;
    wrong.textContent = d.wrong;
    wrong.hidden = !d.wrong;
    body.className = whole || !long ? "idea-text" : "idea-text short";
    body.hidden = !!edit;
    body.replaceChildren(...(d.text ? pieces(d.text, d.beside).map((p) => {
      if (p.text !== undefined) return el(doc, "div", "idea-his", p.text);
      const aside = el(doc, "aside", "idea-since", `“${flat(p.beside.line)}” ${p.beside.says}`);
      if (p.beside.ref && openNote) aside.append(" ", button(doc, w.open, "linkish", () => openNote(p.beside.ref)));
      return aside;
    }) : [el(doc, "p", "dim", d.wrong ? "" : w.none)]));
    row.hidden = !!edit || !!d.wrong;
    const change = button(doc, d.text ? w.change : w.write, "btn", editing);
    controls.push([change, () => true]);
    row.replaceChildren(...(long && d.text ? [button(doc, whole ? w.less : w.whole, "linkish", () => { whole = !whole; draw(); })] : []), ...(d.wrong ? [] : [change]));
    form.hidden = !edit;
    if (edit) {
      const r = el(doc, "div", "act-row");
      r.append(press(w.save, "btn go", () => !!edit && !!edit.input.value.trim() && now() !== edit.text, "idea_save", () => ({ text: now(), was: edit.was })),
        button(doc, w.cancel, "btn", () => { edit = null; draw(); }));
      form.replaceChildren(edit.input, el(doc, "p", "dim small", w.hint), r);
    }
    state.replaceChildren(...(d.state ? [el(doc, "span", "dim", d.state)] : []), ...(d.again ? [press(w.again, "btn", () => true, "idea_look", () => ({}))] : []));
    state.hidden = !state.firstChild;
    openTitle.textContent = d.heading;
    quiet.textContent = d.open.length ? w.quiet : "";
    openList.replaceChildren(...d.open.map(point));
    open.hidden = !d.heading;
    beforeTitle.textContent = w.earlier;
    before.hidden = !d.earlier.length;
    beforeList.replaceChildren(...d.earlier.map((b) => {
      const li = el(doc, "li"), text = el(doc, "div", "idea-his idea-old");
      text.hidden = true;
      li.append(button(doc, b.when, "linkish", async () => {
        text.hidden = !text.hidden;
        if (text.hidden || text.textContent) return;
        try { text.textContent = (await api(`/api/idea?commit=${encodeURIComponent(b.commit)}`)).text; } catch (e) { text.textContent = String(e.message || e); }
      }), text);
      return li;
    }));
    allow();
  }

  return {
    box,
    set(data) { // ★ what he's writing here is never replaced by what comes in
      const s = JSON.stringify(data);
      if (s === sig) return;
      sig = s;
      d = data;
      if (answering && !d.open.some((o) => o.id === answering)) answering = null;
      if (!edit) draw();
    },
    done(name, ok, text) {
      if (working !== name) return false;
      working = null;
      said.className = `acted ${ok ? "" : "warn"}`;
      said.textContent = text;
      if (ok && name === "idea_save") edit = null;
      if (ok && name === "idea_answer") { typed.delete(answering); answering = null; }
      if (ok) draw(); else allow();
      return true;
    },
    setEnabled(c) {
      can = c;
      if (!c.live) working = null;
      allow();
    },
  };
}
