// "Add an agent" (commit 23c): the form on the graph. ★ What would surprise him is said before he adds it, in the server's words, and
// Add it sends what he has seen: the server refuses if there's something he hasn't. Only a real submit sends anything.
import { button, el } from "./dom.js";

export function createNewAgent({ doc, dialog, api, act, live, later = setTimeout, forget = clearTimeout }) {
  const form = el(doc, "form", "new-agent");
  let words = null;
  let parts = null;
  let mine = null; // the request he's waiting for
  let asked = 0; // the latest look at what he entered
  let wait = null;
  let seen = [];

  const ticked = (list) => list.filter((c) => c.checked).map((c) => c.value);
  const entered = () => ({ name: parts.name.value.trim(), good_at: parts.goodAt.value.trim(), folders: ticked(parts.folders), commands: ticked(parts.commands) });
  const say = (lines, tone) => parts.said.replaceChildren(...lines.map((t) => el(doc, "li", tone, t)));

  async function look() {
    const n = (asked += 1);
    const now = entered();
    const q = [["name", now.name], ["good_at", now.good_at], ...now.folders.map((f) => ["folders", f]), ...now.commands.map((c) => ["commands", c])]
      .map(([k, v]) => `${k}=${encodeURIComponent(v)}`).join("&");
    try {
      const d = await api(`/api/newagent_check?${q}`);
      if (n !== asked || mine) return; // he has typed on
      seen = d.surprises;
      parts.add.disabled = !live() || d.wrong.length > 0;
      const touched = now.name || now.good_at || now.folders.length;
      say(d.wrong.length ? (touched ? d.wrong.slice(0, 1) : []) : d.surprises, d.wrong.length ? "dim" : "warn");
    } catch (e) { say([String(e.message || e)], "warn"); }
  }
  const changed = () => {
    parts.add.disabled = true; // until what he has entered now was looked at
    asked += 1;
    forget(wait);
    wait = later(look, 200);
  };

  function box(value, on, note = "") { // a folder or a command to tick
    const label = el(doc, "label", "tick");
    const input = el(doc, "input");
    Object.assign(input, { type: "checkbox", value, checked: on });
    input.addEventListener("change", changed);
    label.append(input, el(doc, "span", "", value));
    if (note) label.append(el(doc, "small", "dim", note));
    return { label, input };
  }
  function field(label, id) {
    const input = el(doc, "input", "field");
    Object.assign(input, { type: "text", id, autocomplete: "off" });
    input.addEventListener("input", changed);
    const l = el(doc, "label", "", label);
    l.setAttribute("for", id);
    return [l, input];
  }

  function build(d) {
    words = d.words;
    const title = el(doc, "h2", "", words.title);
    title.id = "new-title";
    const [nameLabel, name] = field(words.name, "new-name");
    const [goodLabel, goodAt] = field(words.good_at, "new-good-at");
    const list = el(doc, "div", "ticks");
    const folders = [];
    const add = (path, on, note) => {
      const b = box(path, on, note);
      folders.push(b.input);
      list.append(b.label);
      return b.input;
    };
    for (const f of d.folders) add(f.path, false, f.who);
    const [otherLabel, other] = field(words.other, "new-folder");
    const more = () => {
      const path = other.value.trim().replace(/\/+$/, "");
      if (!path) return;
      const there = folders.find((c) => c.value === path);
      if (there) there.checked = true;
      else add(path, true, "");
      other.value = "";
      changed();
    };
    other.addEventListener("keydown", (e) => {
      if (e.key !== "Enter") return;
      e.preventDefault(); // it adds the folder, not the agent
      more();
    });
    const row = el(doc, "div", "act-row");
    row.append(other, button(doc, words.more, "btn", more));
    const runs = el(doc, "div", "ticks");
    const commands = d.commands.map((c) => {
      const b = box(c.name, c.ticked);
      runs.append(b.label);
      return b.input;
    });
    if (d.no_commands) runs.append(el(doc, "p", "dim", d.no_commands));
    const said = el(doc, "ul", "said");
    said.setAttribute("aria-live", "polite");
    const go = el(doc, "button", "btn go", words.add);
    go.type = "submit";
    go.disabled = true;
    const end = el(doc, "div", "act-row");
    end.append(go, button(doc, words.cancel, "btn", () => dialog.close()));
    const group = (heading, ...inside) => {
      const g = el(doc, "fieldset");
      g.append(el(doc, "legend", "", heading), ...inside);
      return g;
    };
    parts = { name, goodAt, folders, commands, said, add: go, other };
    form.replaceChildren(title, nameLabel, name, goodLabel, goodAt,
      group(words.folders, list, ...(d.more ? [el(doc, "p", "dim", d.more)] : []), otherLabel, row), group(words.commands, runs), said, end);
  }

  form.addEventListener("submit", (e) => { // ★ only a real submit: the command writes a note
    e.preventDefault();
    if (!e.isTrusted || !live() || parts.add.disabled || mine) return;
    parts.add.disabled = true;
    mine = act("agent_new", { ...entered(), seen });
  });

  return {
    form,
    async open() {
      mine = null;
      seen = [];
      try { build(await api("/api/newagent")); } catch (e) {
        form.replaceChildren(el(doc, "p", "warn", String(e.message || e)));
      }
      if (!dialog.open) dialog.showModal();
      parts?.name.focus();
    },
    done(m, text) { // whether it was this form's
      if (mine === null || m.id !== mine) return false;
      mine = null;
      if (m.ok) dialog.close();
      else {
        say([text], "warn");
        changed(); // what stopped it is looked at again, so he can add it once he has seen it
      }
      return true;
    },
  };
}
