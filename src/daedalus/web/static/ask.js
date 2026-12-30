// Highlight-to-ask (commit 16d). Any panel card and any chat message is a reference container, marked with
// data-ref-kind and data-ref-id (and data-ref-title). Selecting text inside one shows a small Ask button; a selection
// that spans containers takes their nearest common container, and with none, there's no Ask.
//
// ★ Ask sends nothing. It attaches the selection and where it's from as a chip above the message box (commit 22d: one line
// that opens, so it never pushes what he types out of view); Mohamed types his question and sends it himself. The quote is
// untrusted text (the server says so to DeepSeek), and everything here is set as text.

export const KINDS = ["plan", "task", "iteration", "note", "message", "agent", "item"];
export const MAX_QUOTE = 2000;

const parent = (n) => n && (n.parentElement || n.parentNode || null);
const isContainer = (n) => !!(n && n.dataset && n.dataset.refKind && KINDS.includes(n.dataset.refKind) && n.dataset.refId);

// Every reference container around a node, innermost first.
export function containersOf(node) {
  const out = [];
  for (let n = node; n; n = parent(n)) if (isContainer(n)) out.push(n);
  return out;
}

// The innermost container holding both ends of a selection, or null. Two sibling plans have no common container,
// so a selection across them gets no Ask (★ never just the first one).
export function commonContainer(a, b) {
  const outer = containersOf(b);
  for (const c of containersOf(a)) if (outer.includes(c)) return c;
  return null;
}

export function refOf(container) {
  if (!container) return null;
  const d = container.dataset;
  return { kind: d.refKind, id: String(d.refId).slice(0, 200), title: String(d.refTitle || d.refId).slice(0, 200) };
}

// The selection as a quote block: each line behind "> ", cut at MAX_QUOTE characters.
export function quoteBlock(text) {
  let t = String(text || "").replace(/\r\n?/g, "\n").trim();
  if (t.length > MAX_QUOTE) t = `${t.slice(0, MAX_QUOTE - 1)}…`;
  return t.split("\n").map((line) => `> ${line}`).join("\n");
}

export function chipLabel(ref, quote = "") {
  const said = quote.replace(/^> ?/gm, "").replace(/\s+/g, " ").trim().slice(0, 200);
  return `${ref.kind} · ${ref.title}${said ? `: “${said}”` : ""}`;
}

// The chip above the message box: what he's asking about. ★ It holds the quote; the field holds only what he typed.
export function createChip({ chip, line, whole, input }) {
  return {
    input,
    ref: null,
    quote: "",
    setRef(ref, quote = "") {
      this.ref = ref;
      this.quote = ref ? quote : "";
      chip.hidden = !ref;
      chip.open = false;
      line.textContent = ref ? chipLabel(ref, quote) : "";
      whole.textContent = this.quote.replace(/^> ?/gm, "");
    },
  };
}

// What clicking Ask does: the quote and its source are attached, what's typed stays as it is, the field gets the focus.
// ★ It never sends: there's no send here to call.
export function fillAsk(composer, text, ref) {
  composer.setRef(ref, quoteBlock(text));
  composer.input.focus();
}

// The say message for a send: the quote above the text, and the reference, while the chip is attached.
export function sayMessage(typed, ref, quote = "") {
  const text = ref && quote ? `${quote}\n\n${typed}`.trim() : typed;
  return ref ? { type: "say", text, ref: { kind: ref.kind, id: ref.id, title: ref.title } } : { type: "say", text };
}

// Marks an element as something he can ask about (commit 21c).
export function mark(node, kind, id, title) {
  Object.assign(node.dataset, { refKind: kind, refId: String(id), refTitle: String(title).slice(0, 200) });
  return node;
}

// The floating Ask button (commit 21c): beside a selection inside one container, wherever on the page it is. ★ It opens the
// orchestrator's window with the quote and its source in the message box, and stops there: he sends it himself.
// host(): what the button belongs in, since an open window is above the page. place(x, y): where, in numbers (the CSP).
export function createAsk({ doc, win, button, composer, can, open, host, place }) {
  let now = null; // {text, ref} while the button shows
  let word = false; // a double-click marks a word, wherever it lands: that isn't a selection he made to ask about (commit 26.0)
  const hide = () => {
    now = null;
    button.hidden = true;
  };
  function look() {
    const sel = doc.getSelection();
    const text = sel && !sel.isCollapsed ? sel.toString().trim() : "";
    const box = text && !word && can() ? commonContainer(sel.anchorNode, sel.focusNode) : null;
    if (!box || !sel.rangeCount) return hide();
    const r = sel.getRangeAt(sel.rangeCount - 1).getBoundingClientRect();
    place(Math.round(Math.min(win.innerWidth - 72, Math.max(0, r.right + 4))), Math.round(Math.min(win.innerHeight - 52, Math.max(0, r.bottom + 4))));
    now = { text, ref: refOf(box) };
    host().append(button);
    button.hidden = false;
    return undefined;
  }
  doc.addEventListener("selectionchange", look);
  doc.addEventListener("mousedown", (e) => { word = e.detail === 2; });
  doc.addEventListener("keydown", () => { word = false; }); // he makes it longer with the keys
  button.addEventListener("mousedown", (e) => e.preventDefault()); // keep the selection
  button.addEventListener("click", async () => {
    if (!now) return;
    const { text, ref } = now;
    doc.getSelection()?.removeAllRanges();
    hide();
    await open();
    fillAsk(composer, text, ref);
  });
  return { hide };
}
