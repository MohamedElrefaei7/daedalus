// A small document for the page's own logic: enough of the DOM to build, move and read elements. ★ innerHTML throws.
// The graph checkers draw a few million elements, so what every element can do is written once, and not made for each.
class ClassList {
  constructor(e) { this.e = e; }
  list() { return this.e.className.split(" ").filter(Boolean); }
  toggle(c, on) { if (on) this.add(c); else this.remove(c); }
  add(...cs) {
    const now = this.list();
    this.e.className = [...now, ...cs.filter((c, i) => !now.includes(c) && cs.indexOf(c) === i)].join(" ");
  }
  remove(...cs) { this.e.className = this.list().filter((c) => !cs.includes(c)).join(" "); }
  contains(c) { return ` ${this.e.className} `.includes(` ${c} `); }
}

class Element {
  constructor(doc, tag) {
    Object.assign(this, { tag, className: "", children: [], listeners: {}, attrs: {}, dataset: {}, disabled: false, hidden: false,
      open: false, value: "", _text: "", parent: null, moves: 0 });
    Object.defineProperty(this, "doc", { value: doc }); // out of sight, as nothing on the page reads it
  }
  get classList() { return new ClassList(this); }
  append(...kids) { for (const k of kids) this.insertBefore(typeof k === "string" ? this.doc.text(k) : k, null); }
  insertBefore(kid, before) {
    if (kid === before) return;
    if (before && before.parent !== this) throw new Error("the node to insert before isn't a child of this one");
    if (kid.parent) kid.moves += 1;
    kid.remove();
    kid.parent = this;
    if (before) this.children.splice(this.children.indexOf(before), 0, kid);
    else this.children.push(kid);
  }
  replaceChildren(...kids) { for (const c of this.children) c.parent = null; this.children = []; this.append(...kids); }
  remove() {
    if (this.parent) this.parent.children = this.parent.children.filter((c) => c !== this);
    this.parent = null;
  }
  contains(x) { while (x) { if (x === this) return true; x = x.parent; } return false; }
  setAttribute(k, v) { if (k === "class") this.className = String(v); else this.attrs[k] = String(v); }
  getAttribute(k) { return k === "class" ? this.className : this.attrs[k] ?? null; }
  prepend(...kids) { for (const k of kids.reverse()) this.insertBefore(k, this.children[0] || null); }
  getComputedTextLength() { return this.textContent.length * 11; }
  getContext() { return { measureText: (t) => ({ width: [...t].length * 7.3 }) }; }
  focus() { this.doc.activeElement = this; }
  addEventListener(n, fn) { this.listeners[n] = fn; }
  get parentNode() { return this.parent; }
  get nextSibling() { const s = this.parent?.children || []; return s[s.indexOf(this) + 1] || null; }
  get firstChild() { return this.children[0] || null; }
  get textContent() { return this._text + (this.children.length ? this.children.map((c) => c.textContent).join("|") : ""); }
  set textContent(v) { for (const c of [...this.children]) c.remove(); this._text = String(v); }
  set innerHTML(_v) { throw new Error("nothing here sets innerHTML"); }
  insertAdjacentHTML() { throw new Error("nothing here inserts HTML"); }
}

export function fakeDoc() {
  const doc = { activeElement: null, createElement: (tag) => new Element(doc, tag), createElementNS: (_ns, tag) => new Element(doc, tag),
    text(t) { const e = new Element(doc, "#text"); e._text = t; return e; } };
  return doc;
}
export const find = (n, ok) => (ok(n) ? n : n.children.map((c) => find(c, ok)).find(Boolean));
export function all(n, ok, found = []) {
  if (ok(n)) found.push(n);
  for (const c of n.children) all(c, ok, found);
  return found;
}
export const button = (n, label) => find(n, (e) => e.tag === "button" && e._text === label);
export const byClass = (n, cls) => find(n, (e) => e.className.split(" ").includes(cls));
// What a person can see: nothing inside a hidden element or a closed <details>, except its summary.
export const seen = (n) => (n.hidden ? "" : n._text + (n.tag === "details" && !n.open ? n.children.filter((c) => c.tag === "summary") : n.children)
  .map(seen).filter(Boolean).join("|"));
// As a browser does: a disabled button, and anything inside something inert, takes no click.
const dead = (e) => e.disabled || (() => { for (let x = e; x; x = x.parent) if (x.inert) return true; return false; })();
export const click = (e, trusted = true) => dead(e) ? undefined : e.listeners.click({ isTrusted: trusted, preventDefault() {}, stopPropagation() {} });
