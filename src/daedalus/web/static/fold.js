// One pattern for every panel (commit 16c): collapsible sections with counts, cards that show a title, a one-line
// summary and pills until their ▾ opens them in place, and raw data only behind View source. Plans, Reads, Runs,
// Worktrees and Lint all build with these. They take the document as an argument so `node --test` renders them
// with a tiny fake one.
//
// ★ Every string here is the server's (app/describe.py) or came from Claude, DeepSeek, a note or a run: all of it is
// set with textContent. Nothing in this module sets innerHTML.

function make(doc, tag, cls, text) {
  const e = doc.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined && text !== null) e.textContent = String(text);
  return e;
}

// A section: its title and count in the header, its body shown or hidden by a click on the header.
export function section(doc, { title, count, open = false, key = "" }) {
  const box = make(doc, "div", `fold-section${open ? " open" : ""}`);
  if (key) box.dataset.section = key;
  const head = make(doc, "button", "fold-head");
  head.type = "button";
  const chev = make(doc, "span", "chev", open ? "▾" : "▸");
  head.append(chev, make(doc, "span", "fold-title", title), make(doc, "span", "count", String(count)));
  const body = make(doc, "div", "fold-body");
  body.hidden = !open;
  head.addEventListener("click", () => {
    body.hidden = !body.hidden;
    chev.textContent = body.hidden ? "▸" : "▾";
    box.className = `fold-section${body.hidden ? "" : " open"}`;
  });
  box.append(head, body);
  return { box, body, head };
}

// What a collapsed card shows, and nothing else, in order: its title and pills on one line, then its one-line
// summary.
export function collapsedParts(c) {
  return [c.title, ...(c.pills || []), c.summary || ""];
}

// A card. ``expand(body)`` fills the body the first time the ▾ opens it (it may be async); the body stays
// built after that, and the ▾ only shows or hides it.
export function card(doc, c, expand) {
  const box = make(doc, "div", `fold-card${c.cls ? ` ${c.cls}` : ""}`);
  if (c.ref) {
    box.dataset.refKind = c.ref.kind; // commit 16d: what a highlighted quote refers to
    box.dataset.refId = c.ref.id;
    box.dataset.refTitle = c.ref.title || c.title;
  }
  const head = make(doc, "div", "card-head");
  const chev = make(doc, "button", "chev", "▾");
  chev.type = "button";
  chev.title = "open";
  const title = make(doc, "span", "card-title", c.title);
  const pills = make(doc, "span", "pills");
  for (const p of c.pills || []) pills.append(make(doc, "span", `pill ${pillClass(p)}`, p));
  const summary = make(doc, "div", "card-summary", c.summary || "");
  head.append(chev, title, pills);
  const body = make(doc, "div", "card-body");
  body.hidden = true;
  let built = false;
  const toggle = async () => {
    if (!built && expand) {
      built = true;
      await expand(body);
    }
    body.hidden = !body.hidden;
    chev.textContent = body.hidden ? "▾" : "▴";
    chev.title = body.hidden ? "open" : "close";
  };
  chev.addEventListener("click", toggle);
  box.append(head, summary, body);
  return { box, body, toggle };
}

function pillClass(p) {
  const s = String(p).split(/[: ]/)[0];
  return /^[a-z-]+$/.test(s) ? `pill-${s}` : "";
}

// Raw data (YAML, JSON, a diff), only behind this toggle, inside an opened card.
export function viewSource(doc, raw, label = "View source") {
  const box = make(doc, "details", "view-source");
  box.append(make(doc, "summary", "", label), make(doc, "pre", "mono", raw));
  return box;
}

// A list of plain sentences (the server's).
export function sentences(doc, items, cls = "", ref = null) {
  // ``ref(i)``, if given: each item is a reference container (commit 16d), e.g. one iteration of a task.
  const ul = make(doc, "ul", `sentences${cls ? ` ${cls}` : ""}`);
  items.forEach((s, i) => {
    const li = make(doc, "li", "", s);
    const r = ref ? ref(i) : null;
    if (r) Object.assign(li.dataset, { refKind: r.kind, refId: r.id, refTitle: r.title || s });
    ul.append(li);
  });
  return ul;
}

// A guard checklist: each item {mark, text, detail, held} from the server, ✓ or ✗ as given.
export function checklist(doc, items) {
  const ul = make(doc, "ul", "checklist");
  for (const g of items) {
    const li = make(doc, "li", g.held ? "held" : "failed");
    li.append(make(doc, "span", "mark", g.mark), make(doc, "span", "", ` ${g.text}`));
    if (g.detail) li.title = g.detail;
    ul.append(li);
  }
  return ul;
}
