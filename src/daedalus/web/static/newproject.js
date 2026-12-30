// "New project" (commit 26b): the form in the project menu. ★ It says what will be made before he makes it, in the server's words, and only a
// real submit sends anything. His idea goes as he wrote it: a dropped file's own text, not what a text box makes of it.
import { button, el } from "./dom.js";

const KINDS = /\.(md|markdown|txt|text)$/i;

export function createNewProject({ doc, dialog, api, act, live, later = setTimeout, forget = clearTimeout }) {
  const form = el(doc, "form", "new-agent new-project");
  let words = null;
  let parts = null;
  let most = 0;
  let mine = null; // the request he's waiting for
  let asked = 0; // the latest look at what he entered
  let wait = null;
  let ready = false; // what he has entered now was looked at, and can be made
  let own = false; // the place is one he wrote, and doesn't follow the name
  let file = null; // {text, shown}: a dropped file, as it was and as the box shows it

  const idea = () => (file && parts.idea.value === file.shown ? file.text : parts.idea.value);
  const say = (text, tone = "warn") => { parts.said.textContent = text; parts.said.className = tone; };
  const settle = () => { parts.add.disabled = !ready || !live() || mine !== null; };

  async function look() {
    const n = (asked += 1);
    const q = `name=${encodeURIComponent(parts.name.value)}&place=${encodeURIComponent(own ? parts.place.value : "")}&frontend=${parts.frontend.checked}&idea=${Boolean(idea().trim())}`;
    try {
      const d = await api(`/api/newproject?${q}`);
      if (n !== asked || mine) return; // he has typed on
      if (!own) parts.place.value = d.place;
      const long = idea().length > most;
      ready = !d.wrong && !long;
      parts.makes.replaceChildren(...d.makes.map((t) => el(doc, "li", "", t)));
      parts.will.hidden = !ready;
      say(long ? words.too_long : parts.name.value.trim() ? d.wrong : "");
      settle();
    } catch (e) { say(String(e.message || e)); }
  }
  const changed = () => {
    ready = false;
    settle();
    asked += 1;
    forget(wait);
    wait = later(look, 200);
  };

  async function take(f) { // ★ a text file he dropped or chose, to the letter
    if (!f) return;
    let text = null;
    if (KINDS.test(f.name) && f.size <= most * 4) {
      try { text = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(await f.arrayBuffer()); } catch { text = null; }
    }
    if (text === null || text.includes("\0")) {
      say(f.size > most * 4 ? words.too_long : words.not_text);
      return;
    }
    parts.idea.value = text;
    file = { text, shown: parts.idea.value };
    changed();
  }

  function field(label, id, tag = "input") {
    const input = el(doc, tag, "field");
    Object.assign(input, { id, autocomplete: "off", ...(tag === "input" ? { type: "text" } : { rows: 8 }) });
    const l = el(doc, "label", "", label);
    l.setAttribute("for", id);
    return [l, input];
  }

  function build(d) {
    words = d.words;
    most = d.most;
    file = null;
    own = ready = false;
    const title = el(doc, "h2", "", words.title);
    title.id = "new-project-title";
    const [nameLabel, name] = field(words.name, "project-new-name");
    const [placeLabel, place] = field(words.place, "project-new-place");
    const [ideaLabel, text] = field(words.idea, "project-new-idea", "textarea");
    name.addEventListener("input", changed);
    text.addEventListener("input", changed);
    place.addEventListener("input", () => {
      own = place.value.trim() !== "";
      changed();
    });
    const tick = el(doc, "label", "tick");
    const frontend = el(doc, "input");
    Object.assign(frontend, { type: "checkbox", checked: false }); // ★ his to add
    frontend.addEventListener("change", changed);
    tick.append(frontend, el(doc, "span", "", words.frontend));
    const will = el(doc, "div", "will");
    const makes = el(doc, "ul", "said");
    will.append(el(doc, "strong", "", words.makes), makes);
    will.setAttribute("aria-live", "polite");
    will.hidden = true;
    const said = el(doc, "p", "warn");
    said.setAttribute("aria-live", "polite");
    const go = el(doc, "button", "btn go", words.add);
    go.type = "submit";
    go.disabled = true;
    const end = el(doc, "div", "act-row");
    end.append(go, button(doc, words.cancel, "btn", () => dialog.close()));
    parts = { name, place, idea: text, frontend, makes, will, said, add: go };
    form.replaceChildren(title, nameLabel, name, placeLabel, place, ideaLabel, text, el(doc, "p", "dim", words.idea_note), tick, will, said, end);
  }

  form.addEventListener("dragover", (e) => e.preventDefault());
  form.addEventListener("drop", (e) => {
    e.preventDefault();
    e.stopPropagation(); // not an upload to the project that's open
    if (parts && !mine) take(e.dataTransfer?.files?.[0]);
  });
  form.addEventListener("submit", (e) => { // ★ only a real submit: the command makes a folder
    e.preventDefault();
    if (!e.isTrusted || !live() || !ready || mine) return;
    mine = act("project_new", { name: parts.name.value, place: parts.place.value, idea: idea(), frontend: parts.frontend.checked });
    say(words.making, "dim");
    settle();
  });

  return {
    form,
    take,
    async open() {
      if (mine === null) {
        try { build(await api("/api/newproject")); } catch (e) { form.replaceChildren(el(doc, "p", "warn", String(e.message || e))); }
      }
      if (!dialog.open) dialog.showModal();
      parts?.name.focus();
    },
    done(m, text) { // whether it was this form's
      if (mine === null || m.id !== mine) return false;
      mine = null;
      if (m.ok) dialog.close();
      else {
        changed();
        say(text);
      }
      return true;
    },
  };
}
