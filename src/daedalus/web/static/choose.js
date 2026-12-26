// Choosing what Claude sees, on the graph (commit 21b). ★ A click here changes nothing by itself: it sends one of the
// context actions, the server runs it as /context through the command layer, and what's shown next is what the server
// says the set is. ★ With choosing off, a press is none of this file's business.
import { button, el } from "./dom.js";

// The drawn files a folder on the graph stands for: a root has only its own, any other folder has everything beneath it.
export function under(ix, id) {
  const known = ix.under || (ix.under = new Map()); // asked for every folder at every change, and it stays the same
  if (!known.has(id)) {
    known.set(id, id === "./" || id.endsWith(":") ? ix.folders.get(id).files.map((f) => f.id) : [...ix.files.keys()].filter((f) => f.startsWith(id)));
  }
  return known.get(id);
}

// "all", "some" or "": how much of a file or folder Claude sees. Pure.
export function chosen(ix, seen, id) {
  if (!seen) return "";
  if (ix.files.has(id)) return id in seen.files ? "all" : "";
  if (seen.folders.some((f) => id.startsWith(f))) return "all"; // it is an entry, or inside one
  const files = under(ix, id);
  const n = files.filter((f) => f in seen.files).length;
  return !n ? "" : n === files.length ? "all" : "some";
}

export function createChooser({ doc, stage, see, bar, act, ask, api, graph, live, onError }) {
  const form = el(doc, "form");
  const label = el(doc, "label", "", "What should Claude see?");
  const input = el(doc, "input");
  const find = el(doc, "button", "btn go", "Find");
  const line = el(doc, "p");
  const left = el(doc, "p", "warn");
  const names = el(doc, "p", "dim");
  const sets = el(doc, "details");
  const list = el(doc, "div", "sets");
  const saveForm = el(doc, "form");
  const name = el(doc, "input");
  const save = el(doc, "button", "btn", "Save");
  input.type = name.type = "text";
  input.id = "pick-text";
  label.setAttribute("for", "pick-text");
  input.setAttribute("placeholder", "Everything about signing in");
  input.maxLength = 2000;
  line.setAttribute("role", "status");
  name.setAttribute("aria-label", "A name for this set");
  name.setAttribute("placeholder", "Name this set");
  name.maxLength = 64;
  form.append(label, input, find);
  saveForm.append(name, save);
  sets.append(el(doc, "summary", "", "Saved sets"), list, saveForm);
  bar.append(form, line, left, names, sets);

  let on = false;
  let unread = 0; // names on the graph that don't fit
  let seen = null; // the server's word on the set
  let said = ""; // what the last change did
  let kept = ""; // what the picker was asked for and Claude can't read
  let mine = null; // the picker's change made here, so its Undo is offered
  let asking = null; // the request that's out
  let out = null; // the look that's on its way
  let again = false; // something changed since it left
  let era = 0;
  const sent = new Map(); // an action's id -> the node it was for
  const nodes = new Set(); // nodes with one on the way: a second press waits for the first

  function change(what, args, node = null) {
    if (node !== null && nodes.has(node)) return;
    const id = act(what, args);
    if (!id) return;
    sent.set(id, node);
    if (node !== null) nodes.add(node);
    kept = "";
    if (what !== "context_undo" && what !== "context_pick") mine = null;
  }

  function show() {
    see.textContent = on ? "Done" : seen ? seen.button : "";
    see.hidden = !seen;
    see.setAttribute("aria-pressed", String(on));
    bar.hidden = !on;
    stage.classList.toggle("see", on);
    if (!seen) return;
    const pick = mine && seen.pick && seen.pick.id === mine ? seen.pick : null;
    const first = asking ? "Looking for files…" : pick ? pick.line : said;
    line.className = seen.over || (pick && pick.waits) ? "warn" : "dim";
    line.replaceChildren(doc.createTextNode([first, kept, pick && pick.waits ? "" : seen.now, first ? "" : seen.hint].filter(Boolean).join(" ")));
    if (pick) line.append(" ", pick.waits ? button(doc, "Add them anyway", "link", () => change("context_pick", { id: pick.id, anyway: true }))
      : button(doc, "Undo", "link", () => change("context_undo", { id: pick.id })));
    left.textContent = seen.left.join(" ");
    left.hidden = !seen.left.length;
    showHidden();
    list.replaceChildren(...seen.saved.map((s) => {
      const row = el(doc, "div", "set-row");
      const use = button(doc, s.name, "link", () => change("context_use", { name: s.name }));
      const drop = button(doc, "Delete", "link", () => { // two presses: a deleted set doesn't come back
        if (drop.textContent === "Delete") drop.textContent = `Delete ${s.name}?`;
        else change("context_delete", { name: s.name });
      });
      if (s.active) use.setAttribute("aria-current", "true");
      row.append(use, el(doc, "span", "dim", s.text), drop);
      return row;
    }));
    allow();
  }

  function showHidden() { // ★ the count is the graph's, the words are the server's
    names.hidden = !unread || !seen;
    if (!names.hidden) names.textContent = unread === 1 ? seen.hidden[0] : seen.hidden[1].replace("{n}", unread.toLocaleString("en-US"));
  }

  function allow() {
    for (const e of [input, find]) e.disabled = !live() || !!asking;
    for (const e of [name, save]) e.disabled = !live();
  }

  // ★ One look at a time: a change made meanwhile has one more follow it, so the last one always shows how things are.
  function refresh() {
    if (out) again = true;
    else out = look().finally(() => {
      out = null;
      if (!again) return;
      again = false;
      refresh();
    });
    return out;
  }

  async function look() {
    const mark = era;
    try {
      const got = await api("/api/seen");
      if (mark !== era) return; // another project since
      seen = got;
    } catch (e) {
      if (mark === era) onError(e.message);
      return;
    }
    graph.setSeen(seen);
    show();
  }

  function turn(to) {
    on = to;
    said = kept = "";
    if (!on) mine = null;
    graph.setChoosing(on);
    show();
  }

  see.addEventListener("click", () => turn(!on));
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    const text = input.value.trim();
    if (!e.isTrusted || !text || asking || !live()) return;
    asking = ask(text);
    said = kept = "";
    mine = null;
    show();
  });
  saveForm.addEventListener("submit", (e) => {
    e.preventDefault();
    if (!e.isTrusted || !name.value.trim() || !live()) return;
    change("context_save", { name: name.value.trim() });
    name.value = "";
  });

  return {
    refresh,
    allow,
    on: () => on,
    hidden(n) {
      if (n === unread) return;
      unread = n;
      showHidden();
    },
    off() { if (on) turn(false); },
    reset() { // another project, or a new session
      seen = asking = mine = null;
      era += 1;
      sent.clear();
      nodes.clear();
      turn(false);
    },
    // A press on the graph. True: it was for this. `all`: the folder's own "Add all", not the folder.
    press(ix, id, all = false) {
      if (!on) return false;
      const folder = ix.folders.get(id);
      if (folder && folder.collapsed && !all) graph.toggle(id); // too many to draw at once: open it, or close it again
      else change(chosen(ix, seen, id) === "all" ? "context_rm" : "context_add", { paths: [id] }, id);
      return true;
    },
    done(m, text) { // true: it was one of these
      if (!sent.has(m.id)) return false;
      nodes.delete(sent.get(m.id));
      sent.delete(m.id);
      said = m.ok ? m.line : text;
      refresh();
      return true;
    },
    found(m) {
      if (m.id !== asking) return;
      asking = null;
      mine = m.pick;
      said = m.pick ? "" : m.text;
      kept = m.left_out;
      if (m.ok) input.value = "";
      refresh();
    },
  };
}
