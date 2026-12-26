// A small document for the page's own logic: enough of the DOM to build, move and read elements. ★ innerHTML throws.
export function fakeDoc() {
  const doc = { activeElement: null, createElement(tag) {
    const e = {
      tag, className: "", children: [], listeners: {}, attrs: {}, dataset: {}, disabled: false, hidden: false, open: false,
      value: "", _text: "", parent: null, moves: 0,
      append(...kids) { for (const k of kids) this.insertBefore(typeof k === "string" ? doc.text(k) : k, null); },
      insertBefore(kid, before) {
        if (kid === before) return;
        if (before && before.parent !== this) throw new Error("the node to insert before isn't a child of this one");
        if (kid.parent) kid.moves += 1;
        kid.remove();
        kid.parent = this;
        this.children.splice(before ? this.children.indexOf(before) : this.children.length, 0, kid);
      },
      replaceChildren(...kids) { for (const c of this.children) c.parent = null; this.children = []; this.append(...kids); },
      remove() {
        if (this.parent) this.parent.children = this.parent.children.filter((c) => c !== this);
        this.parent = null;
      },
      contains(x) { return !!x && (x === this || this.contains2(x.parent)); },
      contains2(x) { while (x) { if (x === this) return true; x = x.parent; } return false; },
      setAttribute(k, v) { if (k === "class") this.className = String(v); else this.attrs[k] = String(v); },
      getAttribute(k) { return k === "class" ? this.className : this.attrs[k] ?? null; },
      prepend(...kids) { for (const k of kids.reverse()) this.insertBefore(k, this.children[0] || null); },
      getComputedTextLength() { return this.textContent.length * 11; },
      getContext() { return { measureText: (t) => ({ width: [...t].length * 7.3 }) }; },
      focus() { doc.activeElement = this; },
      addEventListener(n, fn) { this.listeners[n] = fn; },
      classList: {
        set(fn) { const s = new Set(e.className.split(" ").filter(Boolean)); fn(s); e.className = [...s].join(" "); },
        toggle(c, on) { this.set((s) => (on ? s.add(c) : s.delete(c))); },
        add(...cs) { this.set((s) => cs.forEach((c) => s.add(c))); },
        remove(...cs) { this.set((s) => cs.forEach((c) => s.delete(c))); },
        contains(c) { return e.className.split(" ").includes(c); },
      },
      get parentNode() { return this.parent; },
      get nextSibling() { const s = this.parent?.children || []; return s[s.indexOf(this) + 1] || null; },
      get firstChild() { return this.children[0] || null; },
      get textContent() { return this._text + this.children.map((c) => c.textContent).join("|"); },
      set textContent(v) { for (const c of [...this.children]) c.remove(); this._text = String(v); },
      set innerHTML(_v) { throw new Error("nothing here sets innerHTML"); },
      insertAdjacentHTML() { throw new Error("nothing here inserts HTML"); },
    };
    return e;
  }, createElementNS(_ns, tag) { return doc.createElement(tag); }, text(t) { const e = doc.createElement("#text"); e._text = t; return e; } };
  return doc;
}
export const find = (n, ok) => (ok(n) ? n : n.children.map((c) => find(c, ok)).find(Boolean));
export const all = (n, ok) => [...(ok(n) ? [n] : []), ...n.children.flatMap((c) => all(c, ok))];
export const button = (n, label) => find(n, (e) => e.tag === "button" && e._text === label);
export const byClass = (n, cls) => find(n, (e) => e.className.split(" ").includes(cls));
// What a person can see: nothing inside a hidden element or a closed <details>, except its summary.
export const seen = (n) => (n.hidden ? "" : n._text + (n.tag === "details" && !n.open ? n.children.filter((c) => c.tag === "summary") : n.children)
  .map(seen).filter(Boolean).join("|"));
// As a browser does: a disabled button, and anything inside something inert, takes no click.
const dead = (e) => e.disabled || (() => { for (let x = e; x; x = x.parent) if (x.inert) return true; return false; })();
export const click = (e, trusted = true) => dead(e) ? undefined : e.listeners.click({ isTrusted: trusted, preventDefault() {}, stopPropagation() {} });
