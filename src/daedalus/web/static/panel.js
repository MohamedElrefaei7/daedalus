// The panel of cards under the graph (commit 23b): how high it is, and how many rows it has. The handle on its top edge is dragged,
// moved with the arrow keys, or double-clicked for the usual height. ★ The height is remembered in the browser, storage that throws
// means the usual one, and the graph keeps at least GRAPH px whatever is asked for. Both reach the page as CSS variables in a
// constructed stylesheet (the CSP allows no inline style).
export const KEY = "daedalus-cards";
export const USUAL = 200;
export const GRAPH = 340; // px
export const LOW = 72; // px: no card is lower than this
const ROOMY = 100;
const LEAST = 96; // the panel's own least height
const PAD = 12; // over and under the cards
const GAP = 10;
const STEP = 20; // an arrow key
const SHAPE = 2.9; // a card's width to its height, at its best

const tall = (rows, h) => (h - 2 * PAD - GAP * (rows - 1)) / rows;

// How many rows and columns `n` cards make in a panel this size. ★ Three rows at most.
export function shape(n, w, h) {
  let best = [1, Math.max(1, n)];
  let score = -Infinity;
  for (let rows = 1; rows <= Math.min(3, n); rows += 1) {
    const columns = Math.ceil(n / rows);
    const high = tall(rows, h);
    if (rows > 1 && (high < LOW || columns * (rows - 1) >= n)) continue; // too low, or a row with nothing in it
    const now = -Math.abs(Math.log(w / columns / high / SHAPE)) - (columns > 5 ? 1 : 0);
    if (now > score) [best, score] = [[rows, columns], now];
  }
  return best;
}

const number = (x) => (Number.isFinite(Number(x)) && x !== null && x !== "" ? Number(x) : USUAL);
export const within = (want, room) => Math.round(Math.max(LEAST, Math.min(room - GRAPH, want))); // `room`: for the graph and the panel

export function createPanel({ doc, win, work, cards, handle, over = null, getStorage = () => win.localStorage }) { // `over`: what lies above the graph
  let want = USUAL; // what he asked for: a small window doesn't change it
  try { want = number(getStorage().getItem(KEY)); } catch { /* the usual */ }
  let sheet = null;
  try {
    sheet = new win.CSSStyleSheet();
    doc.adoptedStyleSheets = [...doc.adoptedStyleSheets, sheet];
  } catch { /* the usual height, from workspace.css */ }
  let was = "";
  const room = () => work.clientHeight - handle.offsetHeight - (over?.offsetHeight || 0);
  const high = () => within(want, room());
  function fit() {
    if (!work.clientHeight) return; // another page is showing
    const [rows, columns] = shape(cards.children.length, cards.clientWidth, high());
    cards.classList.toggle("low", tall(rows, high()) < ROOMY); // room for three lines, not four
    const now = `:root { --cards: ${high()}px; --columns: ${columns}; }`;
    handle.setAttribute("aria-valuenow", String(high()));
    handle.setAttribute("aria-valuemin", String(LEAST));
    handle.setAttribute("aria-valuemax", String(within(Infinity, room())));
    if (now !== was && sheet) sheet.replaceSync(now);
    was = now;
  }
  const set = (x) => {
    want = x;
    fit();
  };
  const keep = (x) => {
    set(x);
    try { getStorage().setItem(KEY, String(want)); } catch { /* it lasts as long as the page */ }
  };
  handle.addEventListener("pointerdown", (e) => {
    e.preventDefault();
    handle.setPointerCapture?.(e.pointerId);
    const [y, h] = [e.clientY, high()];
    const move = (ev) => set(within(h + y - ev.clientY, room()));
    const up = () => {
      for (const [on, fn] of [["pointermove", move], ["pointerup", up], ["pointercancel", up]]) handle.removeEventListener(on, fn);
      keep(want);
    };
    for (const [on, fn] of [["pointermove", move], ["pointerup", up], ["pointercancel", up]]) handle.addEventListener(on, fn);
  });
  handle.addEventListener("dblclick", () => keep(USUAL));
  handle.addEventListener("keydown", (e) => {
    const by = { ArrowUp: STEP, ArrowDown: -STEP }[e.key];
    if (!by) return;
    e.preventDefault();
    keep(within(high() + by, room()));
  });
  fit();
  return { fit, high };
}
