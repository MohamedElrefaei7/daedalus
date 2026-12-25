// The divider between the orchestrator's two panels (commit 20.0): dragged or moved with the arrow keys, between 30% and
// 70%, and reset with a double-click. ★ It's remembered in the browser, and storage that throws means half and half,
// never a window that doesn't open. The share reaches the page as a CSS variable in a constructed stylesheet (the CSP
// allows no inline style).
export const KEY = "daedalus-split";
export const HALF = 50;

export function clampShare(x) {
  const n = Number(x);
  return Number.isFinite(n) ? Math.min(70, Math.max(30, n)) : HALF;
}

export function loadShare(getStorage) {
  try {
    const raw = getStorage().getItem(KEY);
    return raw ? clampShare(raw) : HALF;
  } catch {
    return HALF;
  }
}

export function saveShare(getStorage, share) {
  try {
    getStorage().setItem(KEY, String(share));
  } catch { /* it lasts as long as the page */ }
}

export function moved(share, key) { // an arrow key on the divider, or null
  return key === "ArrowLeft" ? clampShare(share - 3) : key === "ArrowRight" ? clampShare(share + 3) : null;
}

export function initSplit({ doc, win, box, grip, getStorage = () => win.localStorage }) {
  let share = loadShare(getStorage);
  let sheet = null;
  try {
    sheet = new win.CSSStyleSheet();
    doc.adoptedStyleSheets = [...doc.adoptedStyleSheets, sheet];
  } catch {
    sheet = null; // half and half, from workspace.css
  }
  function set(x) {
    share = clampShare(x);
    if (sheet) sheet.replaceSync(`:root { --share: ${share}%; }`);
    grip.setAttribute("aria-valuenow", String(Math.round(share)));
  }
  const keep = (x) => {
    set(x);
    saveShare(getStorage, share);
  };
  grip.addEventListener("pointerdown", (e) => {
    e.preventDefault();
    grip.setPointerCapture?.(e.pointerId);
    const move = (ev) => {
      const r = box.getBoundingClientRect();
      set(((ev.clientX - r.left) / r.width) * 100);
    };
    const up = () => {
      grip.removeEventListener("pointermove", move);
      grip.removeEventListener("pointerup", up);
      grip.removeEventListener("pointercancel", up);
      saveShare(getStorage, share);
    };
    grip.addEventListener("pointermove", move);
    grip.addEventListener("pointerup", up);
    grip.addEventListener("pointercancel", up);
  });
  grip.addEventListener("dblclick", () => keep(HALF));
  grip.addEventListener("keydown", (e) => {
    const to = moved(share, e.key);
    if (to === null) return;
    e.preventDefault();
    keep(to);
  });
  set(share);
  return { share: () => share };
}
