// The Decisions panel (commit 20.0): everything that waits for Mohamed, one card each, one card open at a time. The
// orchestrator's window and the plans page show the same component.
// ★ A card arriving, changing or moving never closes, moves or clears the open one. ★ Everything here is text.
import { mark } from "./ask.js";
import { steady } from "./careful.js";
import { arrange, el } from "./dom.js";
import { createAnswered, createHandled, createItems, createSwitch } from "./items.js";

export const HOLD_MS = 1000;
const EDGE = 12;

// ★ How far to scroll so that no button is under the pointer (commit 22b). `spots`: each button's {left, right, top, bottom} on
// the screen; `room`: how far it can scroll [up, down]. The smallest move that clears them all, or null if there's none.
export function clearOf(at, spots, room = [Infinity, Infinity], margin = EDGE) {
  const near = spots.filter((s) => at.x > s.left - margin && at.x < s.right + margin);
  const free = (by) => near.every((s) => at.y < s.top - by - margin || at.y > s.bottom - by + margin);
  const tries = [0, ...near.flatMap((s) => [s.top - at.y - margin - 1, s.bottom - at.y + margin + 1])].sort((a, b) => Math.abs(a) - Math.abs(b));
  const found = tries.find((by) => by >= -room[0] && by <= room[1] && free(by));
  return found === undefined ? null : found;
}

// `scroller`: what scrolls round the stack, or null where the browser keeps his place by itself. `mover`: what scrolls it then.
// entries: [{id, small, title, body, last}]. `body` is the caller's element, one per id, kept as it is. `last`: a card
// that's only there to skim, never opened by itself.
export function createStack({ doc, box, empty, scroller = box, mover = scroller, later = setTimeout }) {
  const cards = new Map(); // id -> {node, head, small, title, holder}
  const nothing = el(doc, "p", "none", empty);
  let order = [];
  let current = null;
  let shut = false; // he closed the open one himself, so nothing opens by itself
  let pointer = null; // where it was last, on the screen
  let held = null; // the card whose buttons don't work yet
  const seenAt = (e) => { pointer = { x: e.clientX, y: e.clientY }; };
  for (const name of ["pointermove", "pointerdown"]) box.addEventListener(name, seenAt);

  // ★ A card that opens in place of the one he just answered takes no press for a second, and its buttons aren't where
  // his pointer is: his second click was for the last one.
  function hold(card) {
    release();
    held = card;
    card.holder.inert = true;
    card.node.classList.toggle("held", true);
    later(() => { if (held === card) release(); }, HOLD_MS);
    moveAway(card);
  }

  function release() {
    if (!held) return;
    held.holder.inert = false;
    held.node.classList.toggle("held", false);
    held = null;
  }

  function moveAway(card) {
    if (!mover || !card.node.getBoundingClientRect) return;
    const put = () => { mover.scrollTop += card.node.getBoundingClientRect().top - mover.getBoundingClientRect().top - EDGE; }; // from its top
    box.classList.toggle("room", false);
    put();
    if (!pointer) return;
    const spots = [...card.holder.querySelectorAll("button, textarea")].map((b) => b.getBoundingClientRect()).filter((r) => r.width);
    const by = clearOf(pointer, spots, [mover.clientHeight - 120, EDGE]) ?? clearOf(pointer, spots); // with its title in sight, if it can be
    if (!by) return;
    const to = mover.scrollTop + by;
    if (to < 0 || to > mover.scrollHeight - mover.clientHeight) { // a short list has nowhere to scroll to, so it gets some
      box.classList.toggle("room", true);
      put();
    }
    mover.scrollTop += by;
  }

  function show(id) {
    current = id;
    for (const [k, c] of cards) {
      c.holder.hidden = k !== id;
      c.head.setAttribute("aria-expanded", String(k === id));
      c.node.className = k === id ? "it open" : "it";
    }
  }

  function build(e) {
    const node = el(doc, "div", "it");
    const head = el(doc, "button", "it-head");
    const small = el(doc, "small");
    const title = el(doc, "span");
    const holder = el(doc, "div", "it-body");
    head.type = "button";
    holder.hidden = true;
    node.dataset.id = e.id;
    head.setAttribute("aria-expanded", "false");
    head.append(small, title);
    head.addEventListener("click", () => {
      shut = current === e.id;
      show(shut ? null : e.id);
    });
    node.append(head, holder);
    return { node, head, small, title, holder };
  }

  return {
    set(entries) {
      const had = order, was = current, gone = was !== null && !entries.some((e) => e.id === was);
      const lost = gone && cards.get(was).node.contains(doc.activeElement);
      const open = gone || was === null ? null : cards.get(was).node;
      const before = open ? open.offsetTop : 0;
      for (const [id, c] of [...cards]) {
        if (entries.some((e) => e.id === id)) continue;
        c.node.remove();
        cards.delete(id);
      }
      for (const e of entries) {
        if (!cards.has(e.id)) cards.set(e.id, build(e));
        const c = cards.get(e.id);
        if (c.small.textContent !== e.small) c.small.textContent = e.small;
        if (c.title.textContent !== e.title) c.title.textContent = e.title;
        mark(c.node, "item", e.id, e.title);
        if (c.holder.firstChild !== e.body) c.holder.replaceChildren(e.body);
      }
      order = entries.filter((e) => !e.last).map((e) => e.id);
      arrange(box, [...(order.length ? [] : [nothing]), ...entries.map((e) => cards.get(e.id).node)], open);
      if (open && scroller) scroller.scrollTop += open.offsetTop - before; // ★ what he's reading stays where it is on the screen
      if (gone) { // answered, or settled elsewhere: the next one opens
        const after = had.slice(had.indexOf(was) + 1).find((id) => cards.has(id));
        show(after || order[0] || null);
        if (current) hold(cards.get(current));
        if (lost && current) cards.get(current).head.focus();
      } else if (was === null && !shut && order.length) show(order[0]);
      else show(current); // new cards start closed
    },
    openFirst() { // the window was opened
      shut = false;
      box.classList.toggle("room", false);
      show(order[0] || null);
      if (scroller) scroller.scrollTop = 0;
    },
    only(id) { // ★ this one or none: never another in its place, when it was settled a moment ago
      shut = !cards.has(id);
      box.classList.toggle("room", false);
      show(shut ? null : id);
      if (scroller) scroller.scrollTop = shut ? 0 : cards.get(id).node.offsetTop;
      return !shut;
    },
    open(id) { // false: it isn't here
      if (!cards.has(id)) return false;
      show(id);
      if (scroller) scroller.scrollTop = cards.get(id).node.offsetTop;
      else cards.get(id).node.scrollIntoView?.({ block: "nearest" });
      return true;
    },
    current: () => current,
    count: () => order.length,
  };
}

// What waits for him, whole: the cards, their contents and "Handled for you". ★ The orchestrator's window and a
// plan's page each have one of these, fed the same list from the server, so answering on either settles both.
export function createDecisions({ doc, box, empty, scroller, mover, act, confirm, openNote, openPlan, elsewhere = () => {}, see }) {
  const items = createItems(doc, act, confirm, openPlan, (id) => stack.open(id) || elsewhere(id), openNote); // elsewhere: an item this place doesn't show
  const answered = createAnswered(doc, { act, openNote });
  const handled = createHandled(doc, { act, openNote, see });
  const stack = createStack({ doc, box, empty, scroller, mover });
  let rows = 0; // under "Handled for you"
  const his = createSwitch(doc, act); // under everything else, on his own window only
  return {
    switch: his.box,
    set({ first = [], items: waits, without_you: without, kept }) {
      const settle = steady(box); // ★ a button this moves takes no press for a second
      const done = kept ? handled.update(without || [], kept) : [];
      rows = kept ? handled.count() : 0;
      stack.set([...first, ...items.update(waits), ...done]);
      his.update(kept?.switch);
      settle();
    },
    setAnswered: (list) => answered.update(list), // on their own, outside the stack
    answered: answered.body,
    setEnabled(on) {
      items.setEnabled(on);
      answered.setEnabled(on);
      handled.setEnabled(on);
      his.setEnabled(on);
    },
    wait: items.wait,
    done: items.done,
    openFirst: stack.openFirst,
    open: stack.open,
    only: stack.only,
    count: stack.count,
    handled: () => rows,
  };
}

// ★ The two places that show his list: the orchestrator's window has all of it, a plan's page that plan's. Whatever
// happens to an item in one happens in the other, so an item answered in one can't be answered again in the other.
export function createPlaces(send) {
  const places = []; // {view, plan: () => the plan it shows, or null for everything}
  return {
    add: (view, plan = () => null) => places.push({ view, plan }),
    act(name, args, item) {
      for (const p of places) p.view.wait(item);
      send(name, args, item);
    },
    // `asks`: prompts open now, each in one place only: the plan's page while he's on it (`onPage`), else the window.
    set({ first, asks = [], items, without_you, kept = null }, onPage = false) {
      for (const { view, plan } of places) {
        const ref = plan();
        view.set(ref === null ? { first: onPage ? first : [...asks, ...first], items, without_you, kept }
          : { first: onPage && ref ? asks : [], items: items.filter((i) => ref && i.plan === ref) });
      }
    },
    done: (id, ok, text) => places.map((p) => p.view.done(id, ok, text)).some(Boolean),
    setEnabled: (on) => { for (const p of places) p.view.setEnabled(on); },
  };
}
