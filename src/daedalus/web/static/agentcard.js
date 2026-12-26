// An agent's card (commit 17b), with its lint errors and Fix (commit 21a). ★ Everything on it is text, and Fix is a real
// click: nothing else starts one.
export function createAgentCard(doc, { open, fix, check, openItem }) {
  const el = (tag, cls = "", text = "") => {
    const e = doc.createElement(tag);
    e.className = cls;
    e.textContent = text;
    return e;
  };
  const box = el("div", "agent");
  const main = el("button", "agent-open");
  main.type = "button";
  const parts = { name: el("b"), specialty: el("span", "dim"), doing: el("span", "doing"), state: el("span") };
  main.append(...Object.values(parts));
  main.addEventListener("click", () => open());
  const row = el("div", "lint");
  const count = el("button", "dim lint-count");
  count.type = "button";
  const press = el("button", "btn");
  press.type = "button";
  const list = el("ul", "lint-list");
  const said = el("div", "dim lint-said");
  const look = el("button", "btn"); // "Check now", where "clean" can't be said yet (commit 22a)
  look.type = "button";
  row.append(count, press, look);
  const merge = el("button", "linkish"); // its last fix waits for him: to the item, never the merge itself
  merge.type = "button";
  merge.addEventListener("click", () => openItem(item));
  box.append(main, row, merge, list, said);
  let shown = false; // his choice: a new look never opens or closes it
  let lines = "";
  let live = true;
  let item = "";
  let waits = false; // building the environment takes a while: one press is enough
  const show = () => {
    list.hidden = !shown || !lines;
    count.setAttribute("aria-expanded", String(!list.hidden));
  };
  count.addEventListener("click", () => {
    shown = !shown;
    show();
  });
  press.addEventListener("click", (e) => {
    if (!e.isTrusted || press.disabled) return;
    said.textContent = "";
    fix();
  });
  look.addEventListener("click", (e) => {
    if (!e.isTrusted || look.disabled) return;
    said.textContent = "";
    waits = true;
    allow();
    check();
  });
  const allow = () => {
    press.disabled = !live;
    look.disabled = !live || waits;
  };
  return {
    box,
    update(a) {
      for (const k of Object.keys(parts)) parts[k].textContent = a[k];
      parts.doing.title = a.doing;
      parts.state.className = a.tone;
      count.textContent = a.lint.text;
      count.disabled = !a.lint.lines.length;
      row.hidden = !a.lint.text;
      press.textContent = a.lint.fix;
      press.hidden = !a.lint.fix;
      look.textContent = a.lint.check;
      look.hidden = !a.lint.check;
      item = a.lint.item;
      merge.textContent = a.lint.merge;
      merge.hidden = !a.lint.merge;
      const now = a.lint.lines.join("\n");
      if (now !== lines) {
        lines = now;
        list.replaceChildren(...a.lint.lines.map((l) => el("li", "", l)));
      }
      show();
      allow();
    },
    say(text) {
      said.textContent = text;
      this.free();
    },
    free() {
      waits = false;
      allow();
    },
    setEnabled(yes) {
      live = yes;
      allow();
    },
  };
}
