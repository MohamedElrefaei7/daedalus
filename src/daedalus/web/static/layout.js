// Sidebars that hide and resize (commit 16d). The left sidebar (projects) and the right one (panels) each collapse
// with a toggle (⌘\ for the left, ⌘. for the right) and resize with a drag handle, between 200 px and half the
// window; a double-click on the handle resets it. The chat takes the rest. Below 900 px, opening one sidebar
// collapses the other.
//
// Widths and collapsed state are remembered per browser in localStorage. ★ Storage can throw (private modes,
// blocked cookies): every read and write is in try/catch, and the defaults apply. Widths reach the page as CSS
// variables in one constructed stylesheet (the CSP allows no inline style), so style.css still holds every value.

export const MIN = 200;
export const NARROW = 900;
export const KEY = "daedalus-layout";
export const DEFAULTS = { left: 220, right: 440, leftOpen: true, rightOpen: true };

// A width held to its limits: at least MIN, at most half the window (and MIN wins on a window under 400 px).
export function clampWidth(px, windowWidth) {
  const max = Math.max(MIN, Math.floor(windowWidth / 2));
  const n = Number(px);
  if (!Number.isFinite(n)) return MIN;
  return Math.min(max, Math.max(MIN, Math.round(n)));
}

// The remembered layout, or the defaults when there's none, it's broken, or storage throws.
export function loadLayout(getStorage) {
  try {
    const raw = getStorage().getItem(KEY);
    if (!raw) return { ...DEFAULTS };
    const s = JSON.parse(raw);
    return {
      left: Number.isFinite(s.left) ? s.left : DEFAULTS.left,
      right: Number.isFinite(s.right) ? s.right : DEFAULTS.right,
      leftOpen: typeof s.leftOpen === "boolean" ? s.leftOpen : true,
      rightOpen: typeof s.rightOpen === "boolean" ? s.rightOpen : true,
    };
  } catch {
    return { ...DEFAULTS };
  }
}

export function saveLayout(getStorage, layout) {
  try {
    getStorage().setItem(KEY, JSON.stringify(layout));
    return true;
  } catch {
    return false;
  }
}

// Open or close one side. Below NARROW, opening one closes the other.
export function toggleSide(layout, side, windowWidth, open = null) {
  const key = side === "left" ? "leftOpen" : "rightOpen";
  const next = { ...layout, [key]: open === null ? !layout[key] : open };
  if (next[key] && windowWidth < NARROW) next[side === "left" ? "rightOpen" : "leftOpen"] = false;
  return next;
}

// On a narrow window, both can't be open: the right (panels) gives way.
export function fitWindow(layout, windowWidth) {
  return windowWidth < NARROW && layout.leftOpen && layout.rightOpen ? { ...layout, rightOpen: false } : layout;
}

// The constructed stylesheet's text: the two widths, held to the window's limits.
export function cssFor(layout, windowWidth) {
  return `:root { --sidebar-width: ${clampWidth(layout.left, windowWidth)}px; ` +
    `--panel-width: ${clampWidth(layout.right, windowWidth)}px; }`;
}

// The width a drag gives: the left handle follows the pointer from the left edge; the right one from the right.
export function dragWidth(side, pointerX, windowWidth) {
  return clampWidth(side === "left" ? pointerX : windowWidth - pointerX, windowWidth);
}

// The shortcut a key event is, if any: ⌘\ (or Ctrl-\) the left sidebar, ⌘. (or Ctrl-.) the right one.
export function shortcut(e) {
  if (!(e.metaKey || e.ctrlKey) || e.altKey || e.shiftKey) return null;
  if (e.key === "\\") return "left";
  if (e.key === ".") return "right";
  return null;
}

// Wire it all up. ``doc`` and ``win`` are the page's document and window (a fake in node).
export function initLayout({ doc, win, getStorage = () => win.localStorage }) {
  let layout = fitWindow(loadLayout(getStorage), win.innerWidth);
  let sheet = null;
  try {
    sheet = new win.CSSStyleSheet();
    doc.adoptedStyleSheets = [...doc.adoptedStyleSheets, sheet];
  } catch {
    sheet = null; // no constructed stylesheets: the default widths from style.css stay
  }
  const app = doc.getElementById("app");

  function render() {
    if (sheet) sheet.replaceSync(cssFor(layout, win.innerWidth));
    app.classList.toggle("left-closed", !layout.leftOpen);
    app.classList.toggle("right-closed", !layout.rightOpen);
    for (const side of ["left", "right"]) {
      const b = doc.getElementById(`toggle-${side}`);
      const open = side === "left" ? layout.leftOpen : layout.rightOpen;
      if (b) {
        b.setAttribute("aria-expanded", String(open));
        b.title = `${open ? "hide" : "show"} the ${side === "left" ? "projects" : "panels"} (${side === "left" ? "⌘\\" : "⌘."})`;
      }
    }
  }

  function set(next) {
    layout = next;
    saveLayout(getStorage, layout);
    render();
  }

  function toggle(side) {
    set(toggleSide(layout, side, win.innerWidth));
  }

  for (const side of ["left", "right"]) {
    const b = doc.getElementById(`toggle-${side}`);
    if (b) b.addEventListener("click", () => toggle(side));
    const handle = doc.getElementById(`resize-${side}`);
    if (!handle) continue;
    handle.addEventListener("pointerdown", (e) => {
      e.preventDefault();
      handle.setPointerCapture?.(e.pointerId);
      const move = (ev) => {
        layout = { ...layout, [side]: dragWidth(side, ev.clientX, win.innerWidth) };
        render();
      };
      const up = () => {
        handle.removeEventListener("pointermove", move);
        handle.removeEventListener("pointerup", up);
        set(layout);
      };
      handle.addEventListener("pointermove", move);
      handle.addEventListener("pointerup", up);
    });
    handle.addEventListener("dblclick", () => set({ ...layout, [side]: DEFAULTS[side] }));
  }
  doc.addEventListener("keydown", (e) => {
    const side = shortcut(e);
    if (!side) return;
    e.preventDefault();
    toggle(side);
  });
  win.addEventListener("resize", () => {
    layout = fitWindow(layout, win.innerWidth);
    render();
  });
  render();
  return { get: () => ({ ...layout }), toggle, css: () => cssFor(layout, win.innerWidth) };
}
