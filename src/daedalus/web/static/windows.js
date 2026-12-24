// An agent's window (commit 17b): its transcript, one entry per action. ★ Everything in it came from a model, a note or
// a run, so every string is set with textContent and never parsed as HTML.
const KINDS = { write: "write", ask: "ask", answer: "ask" };

export function entryNode(doc, e, { onUndo, onNote } = {}) {
  const el = (tag, cls, text) => {
    const n = doc.createElement(tag);
    n.className = cls;
    if (text !== undefined) n.textContent = text;
    return n;
  };
  const box = el("div", `entry act-${KINDS[e.kind] || (e.kind === "say" ? "say" : "read")}${e.open ? " open" : ""}${e.outcome && e.outcome !== "ok" ? " bad" : ""}`);
  if (e.label) box.append(el("div", "did", e.label));
  for (const l of e.lines) box.append(el("div", `ln ${l.cls}`, l.text));
  const button = (label, go) => {
    const b = el("button", "btn", label);
    b.type = "button";
    b.addEventListener("click", (ev) => { if (ev.isTrusted) go(); });
    return b;
  };
  if (e.ref && onNote) box.append(button("Open", () => onNote(e.ref))); // a note an agent wrote
  if (e.undo && onUndo) box.append(button("Undo", () => onUndo(e.undo)));
  return box;
}

// Scroll only when already at the bottom: Mohamed reading back is never moved.
export const atBottom = (log) => log.scrollHeight - log.scrollTop - log.clientHeight < 60;

export function createLog({ doc, log, fetchEntries, onUndo, onNote }) {
  let agent = null;
  let shown = new Map(); // span -> its element
  const times = new WeakMap(); // an entry's element -> when it began
  let cursor = { event: 0, row: 0 };
  let running = null;
  let again = false;

  function keepingPlace(change) {
    const end = atBottom(log);
    change();
    if (end) log.scrollTop = log.scrollHeight;
  }

  function place(e, before) {
    const node = entryNode(doc, e, { onUndo, onNote });
    times.set(node, Date.parse(e.at));
    if (shown.has(e.span)) shown.get(e.span).replaceWith(node);
    else log.insertBefore(node, before);
    shown.set(e.span, node);
  }

  async function load() {
    const mine = agent;
    const got = await fetchEntries(mine, cursor);
    if (mine !== agent) return; // another window opened meanwhile
    cursor = { event: got.event, row: got.row };
    keepingPlace(() => {
      if (got.earlier) {
        const note = doc.createElement("div");
        note.className = "aside";
        note.textContent = got.earlier;
        log.append(note);
      }
      for (const e of got.entries) place(e, null);
      for (const m of got.messages || []) { // one message is one entry, however often it comes; it's where it was sent
        const at = Date.parse(m.at);
        place(m, [...log.children].find((n) => times.get(n) > at) || null);
      }
    });
  }

  function refresh() {
    if (!agent) return Promise.resolve();
    if (running) { // one at a time, and once more for what came meanwhile
      again = true;
      return running;
    }
    running = load().catch(() => {}).finally(() => {
      running = null;
      if (again) {
        again = false;
        refresh();
      }
    });
    return running;
  }

  return {
    refresh,
    agent: () => agent,
    async open(slug) {
      agent = slug;
      shown = new Map();
      cursor = { event: 0, row: 0 };
      log.replaceChildren();
      await refresh();
      log.scrollTop = log.scrollHeight;
    },
    close() { agent = null; },
    append(node) { keepingPlace(() => log.append(node)); },
  };
}
