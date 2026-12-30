// Small helpers the workspace's and the plans page's pieces share (commit 20.0). ★ Text only: nothing here parses HTML.
export function el(doc, tag, cls, text) {
  const e = doc.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

// ★ Only a real click.
export function button(doc, label, cls, go) {
  const b = el(doc, "button", cls, label);
  b.type = "button";
  b.addEventListener("click", (e) => { if (e.isTrusted) go(e); });
  return b;
}

// A field as tall as what's in it, up to `lines` lines; past that it scrolls.
export function grow(field, lines = 6) {
  field.rows = 1;
  while (field.rows < lines && field.scrollHeight > field.clientHeight) field.rows += 1;
}

// Scroll only when already at the bottom: Mohamed reading back is never moved.
export const atBottom = (log) => log.scrollHeight - log.scrollTop - log.clientHeight < 60;

// A conversation that was at its end is there after its box changed size too (commit 26.0): the size changes first, and nobody scrolled.
export function stayAtEnd(log, Observer = globalThis.ResizeObserver) {
  let end = true;
  log.addEventListener("scroll", () => { end = atBottom(log); });
  if (Observer) new Observer(() => { if (end) log.scrollTop = log.scrollHeight; }).observe(log);
}

// Makes `box` hold exactly `nodes`, in order. ★ `keep` (the node he's reading or typing in) is never moved: the others
// are placed round it, so its focus, its caret and its scroll stay.
export function arrange(box, nodes, keep = null) {
  const want = new Set(nodes);
  for (const c of [...box.children]) if (!want.has(c)) c.remove();
  const pin = keep && keep.parentNode === box ? nodes.indexOf(keep) : -1; // one that isn't in the box yet has no place to keep
  if (pin < 0) {
    let at = box.firstChild;
    for (const n of nodes) {
      if (n === at) at = at.nextSibling;
      else box.insertBefore(n, at);
    }
    return;
  }
  for (let i = pin - 1; i >= 0; i -= 1) if (nodes[i].nextSibling !== nodes[i + 1]) box.insertBefore(nodes[i], nodes[i + 1]);
  for (let i = pin + 1; i < nodes.length; i += 1) {
    if (nodes[i - 1].nextSibling !== nodes[i]) box.insertBefore(nodes[i], nodes[i - 1].nextSibling);
  }
}
