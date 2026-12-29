// The Versions page (commit 25a): what's in the project and what isn't yet, and the conversation with version control beside it.
// ★ It shows what the server sends, all of it as text, and a button sends exactly what the server put on it. Nothing here decides anything.
import { arrange, button, el } from "./dom.js";
import { carefulButton, steady } from "./careful.js";

const ELSEWHERE = new Set(["change", "update"]); // these are the plan's own actions, the same as on its page

export function createVersions({ doc, box, api, act, send }) {
  const main = el(doc, "div", "v-main"), side = el(doc, "aside", "v-side"), title = el(doc, "h1"), list = el(doc, "div", "v-list");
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
  main.append(title, list);
  let data = null, on = false, enabled = false, asked = 0, waiting = null, ready = false;
  const said = new Map(), needs = new Map(); // id -> { node, text }: one that didn't change isn't drawn again

  function press(b) {
    problem.hidden = true;
    if (ELSEWHERE.has(b.do)) act(b.do, b.args);
    else send({ type: "versions_press", do: b.do, args: b.args });
  }
  const buttons = (list_) => {
    if (!list_.length) return [];
    const row = el(doc, "div", "row");
    row.append(...list_.map((b, i) => carefulButton(doc, b.label, i ? "btn" : "btn go", () => press(b))));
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
    node.append(...more(w.facts, s.facts), ...more(w.technical, s.technical ? [s.technical] : []), ...buttons(s.buttons));
    return node;
  }

  function needRow(n) {
    const node = el(doc, "div", "v-need");
    const ul = el(doc, "ul", "said v-checks");
    ul.append(...n.checks.map((c) => el(doc, "li", c.ok ? "good" : "warn", c.text)));
    node.append(el(doc, "h3", "", n.title), el(doc, "p", "", n.text), ...(n.checks.length ? [ul] : []), ...buttons(n.buttons));
    return node;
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
    const wants = kept(needs, data.needs, "key", needRow);
    const all = data.works.map((x) => {
      const row = el(doc, "div", "v-work");
      row.append(el(doc, "span", "", x.title), el(doc, "span", x.tone || "dim", x.state));
      return row;
    });
    arrange(list, [...(wants.length ? [el(doc, "h2", "", w.needs), ...wants] : []), el(doc, "h2", "", w.all), ...(all.length ? all : [el(doc, "p", "dim", w.none)])]);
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
    moved() { // at most a few times a second
      if (!on || waiting) return;
      waiting = setTimeout(() => {
        waiting = null;
        refresh();
      }, 150);
    },
    told(text) { if (on) tell(text); },
    setEnabled(can) {
      enabled = can;
      able();
    },
  };
}
