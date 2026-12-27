// The checkup (commit 22e): what a plan needs from the project, and whether it's there. The same list opens from the
// project's menu and sits beside Approve and Run on a plan's page. ★ It shows the server's rows as text and decides
// nothing: each button is an action the server checks again.
import { button, el } from "./dom.js";

export function createCheckup({ doc, act, openNote, changed }) {
  const box = el(doc, "div", "checkup");
  const rows = el(doc, "ul", "lines");
  const again = button(doc, "", "btn", () => press("checkup", {}));
  const said = el(doc, "p", "acted dim");
  const typed = new Map(); // agent -> what he has typed, kept while the list is asked for again
  let live = false;
  let mine = null; // the action he's waiting for
  let controls = [];
  const claude = el(doc, "p", "dim small"); // whose login and usage planning takes: said once, here
  box.append(rows, again, claude, said);

  const allow = () => { for (const c of [again, ...controls]) c.disabled = !live || mine !== null; };
  function press(name, args) {
    if (!live || mine !== null) return;
    mine = act(name, args);
    if (mine === null) return;
    said.className = "acted dim";
    said.textContent = "";
    allow();
  }

  function row(r, d) {
    const li = el(doc, "li", { ok: "ok", problem: "warn", unknown: "warn" }[r.state] || "");
    li.append(el(doc, "span", "", `${r.mark} ${r.text}`));
    if (r.how) li.append(el(doc, "small", "dim", r.how));
    if (r.do) {
      const b = button(doc, r.do_label, "btn go", () => press("setup", { what: r.do }));
      b.setAttribute("aria-label", `${r.do_label}: ${r.text}`);
      controls.push(b);
      li.append(b);
    }
    if (r.owns && r.state !== "ok") { // the files that fit, for him to change and save
      const form = el(doc, "div", "act-row");
      const field = el(doc, "input", "field");
      field.type = "text";
      field.value = typed.has(r.agent) ? typed.get(r.agent) : r.owns;
      field.setAttribute("aria-label", d.owns_label);
      field.title = d.owns_label;
      field.addEventListener("input", () => typed.set(r.agent, field.value));
      const save = button(doc, d.save, "btn", () => press("owns", { agent: r.agent, owns: field.value.trim() }));
      controls.push(field, save);
      form.append(field, save);
      li.append(form);
    }
    if (r.note && r.state !== "ok") li.append(button(doc, d.open, "linkish", () => openNote(r.note)));
    return li;
  }

  return {
    box,
    show(d) {
      controls = [];
      again.textContent = d.again;
      claude.textContent = d.claude || "";
      rows.replaceChildren(...d.rows.map((r) => row(r, d)));
      allow();
    },
    check: () => press("checkup", {}),
    done(m, text) { // whether it was this list's
      if (mine === null || m.id !== mine) return false;
      mine = null;
      if (m.ok && m.name === "owns") typed.clear();
      said.className = `acted ${m.ok ? "dim" : "warn"}`;
      said.textContent = m.name === "checkup" && m.ok ? "" : text; // the list itself says how the checkup went
      allow();
      changed();
      return true;
    },
    setEnabled(c) {
      live = c.actions;
      if (!c.live) mine = null; // its answer went to another tab
      allow();
    },
  };
}
