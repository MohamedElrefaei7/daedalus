// An agent's card (commit 23b): its name, what it's doing, a line when something is wrong, and a dot. The whole card opens its
// window. ★ Everything on it is text. ★ The dot is green only while a call, a tool or a command is running for it right now, and
// there's none while the page has no connection, because then it doesn't know.
const make = (doc) => (tag, cls = "", text = "") => {
  const e = doc.createElement(tag);
  e.className = cls;
  e.textContent = text;
  return e;
};

export function createAgentCard(doc, { open, point }) {
  const el = make(doc);
  const box = el("button", "agent");
  box.type = "button";
  const parts = { name: el("b"), doing: el("span", "doing"), state: el("span", "state") };
  const dot = el("span", "dot");
  dot.setAttribute("role", "img");
  dot.hidden = true;
  box.append(...Object.values(parts), dot);
  box.addEventListener("click", () => open());
  for (const on of ["pointerenter", "focus"]) box.addEventListener(on, () => point(true)); // its nametag on the graph
  for (const off of ["pointerleave", "blur"]) box.addEventListener(off, () => point(false));
  let known = false; // whether the page is connected
  let light = "";
  const show = () => { dot.hidden = !known || !light; };
  return {
    box,
    update(a) { // ★ the same element every time, so the pointer and the keyboard stay where they are
      for (const k of Object.keys(parts)) if (parts[k].textContent !== a[k]) parts[k].textContent = a[k];
      parts.doing.title = a.doing;
      parts.state.className = `state ${a.tone}`;
      light = a.dot;
      dot.classList.toggle("on", a.working);
      dot.setAttribute("aria-label", a.dot);
      dot.setAttribute("data-say", a.dot);
      show();
    },
    setKnown(yes) {
      known = yes;
      show();
    },
  };
}

// Every agent's card, in order. ★ A card that's there already isn't touched when another comes or goes, so it keeps the focus.
export function createCards(doc, box, { open, point }) {
  const cards = new Map();
  let known = false;
  return {
    set(agents) {
      for (const [slug, c] of cards) {
        if (agents.some((a) => a.slug === slug)) continue;
        c.box.remove();
        cards.delete(slug);
      }
      let after = null; // the card before this one
      for (const a of agents) {
        if (!cards.has(a.slug)) {
          cards.set(a.slug, createAgentCard(doc, { open: () => open(a.slug), point: (on) => point(a.slug, on) }));
          cards.get(a.slug).setKnown(known);
        }
        const c = cards.get(a.slug);
        const place = after ? after.nextSibling : box.firstChild;
        if (place !== c.box) box.insertBefore(c.box, place);
        after = c.box;
        c.update(a);
      }
    },
    setKnown(yes) {
      known = yes;
      for (const c of cards.values()) c.setKnown(yes);
    },
  };
}

// An agent's lint errors, with Fix (commit 21a), in its window since 23b. ★ Fix is a real click: nothing else starts one.
export function createLint(doc, { fix, check, openItem }) {
  const el = make(doc);
  const button = (cls) => Object.assign(el("button", cls), { type: "button" });
  const box = el("div", "lints");
  const row = el("div", "lint");
  const count = button("dim lint-count");
  const press = button("btn");
  const look = button("btn"); // "Check now", where "clean" can't be said yet (commit 22a)
  row.append(count, press, look);
  const merge = button("linkish"); // its last fix waits for him: to the item, never the merge itself
  const list = el("ul", "lint-list");
  const said = el("div", "dim lint-said");
  box.append(row, merge, list, said);
  const shown = new Set(); // whose are open. His choice: a new look never opens or closes them
  const told = new Map(); // agent -> what came of the last thing he asked for
  let who = null;
  let lines = "";
  let live = true;
  let item = "";
  let waits = false; // building the environment takes a while: one press is enough
  const show = () => {
    list.hidden = !shown.has(who) || !lines;
    count.setAttribute("aria-expanded", String(!list.hidden));
  };
  const allow = () => {
    press.disabled = !live;
    look.disabled = !live || waits;
  };
  merge.addEventListener("click", () => openItem(item));
  count.addEventListener("click", () => {
    if (!shown.delete(who)) shown.add(who);
    show();
  });
  press.addEventListener("click", (e) => {
    if (!e.isTrusted || press.disabled) return;
    said.textContent = "";
    fix(who);
  });
  look.addEventListener("click", (e) => {
    if (!e.isTrusted || look.disabled) return;
    said.textContent = "";
    waits = true;
    allow();
    check(who);
  });
  return {
    box,
    update(slug, lint) { // the window's agent, or none
      if (slug !== who) said.textContent = told.get(slug) || "";
      who = slug;
      box.hidden = !lint || !lint.text;
      if (!lint) return;
      count.textContent = lint.text;
      count.disabled = !lint.lines.length;
      press.textContent = lint.fix;
      press.hidden = !lint.fix;
      look.textContent = lint.check;
      look.hidden = !lint.check;
      item = lint.item;
      merge.textContent = lint.merge;
      merge.hidden = !lint.merge;
      const now = lint.lines.join("\n");
      if (now !== lines) {
        lines = now;
        list.replaceChildren(...lint.lines.map((l) => el("li", "", l)));
      }
      show();
      allow();
    },
    say(slug, text) {
      told.set(slug, text);
      if (slug === who) said.textContent = text;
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
