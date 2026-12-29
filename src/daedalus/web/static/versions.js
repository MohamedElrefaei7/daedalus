// The Versions page (commits 25a and 25b): the project as a tree, what he picked on it, and the conversation with version control beside it.
// ★ It shows what the server sends, all of it as text, and a button sends exactly what the server put on it. Nothing here decides anything.
import { arrange, button, el } from "./dom.js";
import { carefulButton, steady } from "./careful.js";
import { createTree } from "./tree.js";

const ELSEWHERE = new Set(["change", "update"]); // these are the plan's own actions, the same as on its page

export function createVersions({ doc, box, api, act, send, open = () => {}, still }) {
  const main = el(doc, "div", "v-main"), side = el(doc, "aside", "v-side"), title = el(doc, "h1"), wants = el(doc, "div", "v-wants"), stage = el(doc, "div", "v-tree");
  const list = el(doc, "details", "v-list"), panel = el(doc, "section", "v-panel");
  const head = el(doc, "div", "v-head"), name = el(doc, "b"), about = el(doc, "span", "dim"), auto = el(doc, "label", "v-auto"), autoText = el(doc, "span");
  const pick = el(doc, "select"), log = el(doc, "div", "v-log"), key = el(doc, "div", "v-key"), form = el(doc, "form", "v-say"), field = el(doc, "input"), go = el(doc, "button", "btn go");
  const problem = el(doc, "p", "v-problem warn");
  log.setAttribute("role", "log");
  log.tabIndex = 0;
  problem.setAttribute("role", "status");
  field.autocomplete = "off";
  field.maxLength = 2000;
  go.type = "submit";
  problem.hidden = true;
  head.append(name, about);
  auto.append(autoText, pick);
  form.append(field, go);
  side.append(head, auto, log, problem, key, form);
  panel.setAttribute("aria-live", "polite");
  main.append(title, wants, stage, panel, list);
  const tree = createTree({ doc, box: stage, list, still, onPick: (key) => look(key) });
  let wanted = ""; // what the strip led to: it's picked once the tree with it is here
  let data = null, on = false, enabled = false, asked = 0, waiting = null, ready = false;
  const said = new Map(); // id -> { node, text }: one that didn't change isn't drawn again

  function press(b) {
    problem.hidden = true;
    if (b.do === "open") open(b.args); // a place on this page, and nothing else
    else if (ELSEWHERE.has(b.do)) act(b.do, b.args);
    else send({ type: "versions_press", do: b.do, args: b.args });
  }
  const buttons = (list_, which = false) => { // ★ `which`: he's asked which one he means, and none of them stands out as if it were suggested
    if (!list_.length) return [];
    const row = el(doc, "div", "row");
    row.append(...list_.map((b, i) => carefulButton(doc, b.label, i || (list_.length > 1 && which) ? "btn" : "btn go", () => press(b))));
    return [row];
  };
  const more = (words, lines) => {
    if (!lines.length) return [];
    const d = el(doc, "details", "v-more"), ul = el(doc, "ul", "said");
    d.append(el(doc, "summary", "", words), ul);
    ul.append(...lines.map((l) => el(doc, "li", "", l)));
    return [d];
  };

  function sayRow(s) {
    const w = data.words, node = el(doc, "div", { him: "v-him", it: "v-it", asked: "v-oc", answered: "v-oc" }[s.who]);
    if (s.who === "asked" || s.who === "answered") {
      const p = el(doc, "p");
      p.append(el(doc, "b", "", w[s.who]), ` ${s.text}`);
      node.append(p);
      return node;
    }
    node.append(el(doc, "p", "", s.text));
    if (s.link) { // ★ the server only sends one to a copy that runs on this machine
      const a = el(doc, "a", "linkish", w.open);
      if (/^http:\/\/(?:127\.0\.0\.1|localhost):\d+(?:\/|$)/.test(s.link)) {
        a.href = s.link;
        a.target = "_blank";
        a.rel = "noopener noreferrer";
        node.append(a);
      }
    }
    if (s.line) node.append(el(doc, "div", "code", s.line));
    node.append(...more(w.facts, s.facts), ...more(w.technical, s.technical ? [s.technical] : []), ...buttons(s.buttons, Boolean(s.which)));
    return node;
  }

  // What he picked: one sentence, where it stands, what was checked, and what he can do with it.
  let shownItem = "", looking = 0;
  async function look(key) {
    const mine = looking += 1;
    try {
      const { item } = await api(`/api/version_item?key=${encodeURIComponent(key)}`);
      if (mine === looking && on) drawItem(item);
    } catch (e) {
      if (mine === looking) tell(String(e.message || e));
    }
  }
  function drawItem(n) {
    const text = JSON.stringify(n), w = data.words;
    if (text === shownItem) return;
    shownItem = text;
    const settle = steady(box);
    if (!n) {
      panel.replaceChildren();
      settle();
      return;
    }
    const lines = (cls, rows) => {
      const ul = el(doc, "ul", cls);
      ul.append(...rows);
      return ul;
    };
    panel.replaceChildren(el(doc, "h2", "", n.title), el(doc, "p", n.tone || "dim", n.said), ...(n.about ? [el(doc, "p", "", n.about)] : []),
      ...n.notes.map((x) => el(doc, "p", "", x)),
      ...(n.checks.length ? [el(doc, "h3", "", w.checked), lines("said v-checks", n.checks.map((c) => el(doc, "li", c.ok ? "good" : "warn", c.text)))] : []),
      ...(n.parts.length ? [el(doc, "h3", "", w.parts), lines("said", n.parts.map((x) => el(doc, "li", "", x)))] : []),
      ...(n.line ? [el(doc, "p", "dim", w.where), el(doc, "div", "code", n.line)] : []), ...buttons(n.buttons));
    settle();
    able();
  }

  const kept = (rows, items, id, build) => {
    const next = items.map((x) => {
      const text = JSON.stringify(x), was = rows.get(x[id]);
      return [x[id], was && was.text === text ? was : { node: build(x), text }];
    });
    rows.clear();
    for (const [k, v] of next) rows.set(k, v);
    return next.map(([, v]) => v.node);
  };

  function draw() {
    const w = data.words;
    if (!ready) {
      ready = true;
      title.textContent = w.page;
      name.textContent = w.name;
      about.textContent = w.about;
      autoText.textContent = w.finished;
      for (const v of ["add", "ask"]) {
        const o = el(doc, "option", "", w[v]);
        o.value = v;
        pick.append(o);
      }
      field.placeholder = w.hint;
      field.setAttribute("aria-label", w.hint);
      go.textContent = w.send;
      key.append(...data.starters.map((s) => button(doc, s, "btn", () => say(s))));
      box.append(main, side);
    }
    pick.value = data.finished;
    const low = log.scrollHeight - log.scrollTop - log.clientHeight < 60 || !log.children.length;
    const settle = steady(box);
    const rows = kept(said, data.said, "id", sayRow);
    const busy = data.busy ? [Object.assign(el(doc, "p", "dim v-busy", w.busy))] : [];
    arrange(log, [...(rows.length ? rows : [el(doc, "p", "dim", w.empty)]), ...busy]);
    arrange(wants, data.needs.length ? [el(doc, "span", "warn", w.needs), ...data.needs.map((n) => button(doc, n.title, "btn", () => {
      tree.pick(n.key);
      look(n.key);
    }))] : []);
    tree.update(data.tree, w);
    if (!data.tree.points.length) arrange(panel, [el(doc, "p", "dim", w.none)]);
    if (wanted && tree.has(wanted)) tree.pick(wanted);
    wanted = "";
    if (!tree.has(tree.picked())) { // it opens on what needs him, else on the newest thing
      const newest = data.tree.points[data.tree.points.length - 1];
      tree.pick(data.needs[0]?.key || data.tree.works.find((x) => x.to === data.tree.points.length - 1)?.key || newest?.key || "");
    }
    if (tree.picked()) look(tree.picked());
    settle();
    if (low) log.scrollTop = log.scrollHeight;
    able();
  }

  async function refresh() {
    const mine = asked += 1;
    try {
      const d = await api("/api/versions");
      if (mine !== asked || !on) return;
      data = d;
      draw();
    } catch (e) {
      if (mine === asked) tell(String(e.message || e));
    }
  }
  function tell(text) {
    problem.textContent = text;
    problem.hidden = !text;
  }
  function able() {
    for (const c of [pick, field, go]) c.disabled = !enabled;
    for (const b of box.querySelectorAll("button")) b.disabled = !enabled;
  }
  function say(text) {
    if (!text.trim() || !enabled) return;
    tell("");
    if (send({ type: "versions_say", text: text.trim() })) field.value = "";
  }
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    say(field.value);
  });
  pick.addEventListener("change", (e) => {
    if (e.isTrusted && enabled) act("finished", { value: pick.value });
  });

  return {
    show(now) {
      on = now;
      if (on) refresh();
    },
    pick(key) { wanted = key; }, // before show()
    moved() { // at most a few times a second
      if (!on || waiting) return;
      waiting = setTimeout(() => {
        waiting = null;
        refresh();
      }, 150);
    },
    fit() { if (on && data) tree.fit(); },
    told(text) { if (on) tell(text); },
    setEnabled(can) {
      enabled = can;
      able();
    },
  };
}
