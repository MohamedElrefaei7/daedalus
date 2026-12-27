// ★ No button that accepts, merges or approves works in the first second it's on the screen (commit 23.0): a lesson was once kept
// in under two, by a press meant for what was there before. The browser says when a button came into sight, and the press says
// when it was made; both are on one clock. A button that a change to the list moved starts its second again.
import { button } from "./dom.js";

export const READY_MS = 1000;
const since = new WeakMap(); // button -> when it came into sight; none while it's out of sight
const now = () => globalThis.performance.now();
let watcher = null;

// Observer: IntersectionObserver, or a test's own. None (a page with no layout, in the JS tests): nothing is held back.
export function watchWith(Observer) {
  watcher = Observer ? new Observer((seen) => {
    for (const e of seen) {
      if (!e.isIntersecting) since.delete(e.target);
      else if (!since.has(e.target)) start(e.target, e.time);
    }
  }) : null;
}
watchWith(globalThis.IntersectionObserver);

function start(b, at) {
  since.set(b, at);
  b.classList.toggle("fresh", true);
  setTimeout(() => { if (since.get(b) === at || !since.has(b)) b.classList.toggle("fresh", false); }, READY_MS);
}

export const guard = (b) => {
  if (watcher) watcher.observe(b);
  return b;
};

// Whether this press came too soon. One the browser never saw on the screen is always too soon.
export function early(b, e) {
  return watcher !== null && !(since.has(b) && e.timeStamp - since.get(b) >= READY_MS);
}

export function carefulButton(doc, label, cls, go) {
  const b = guard(button(doc, label, cls, (e) => { if (!early(b, e)) go(e); }));
  return b;
}

// Call it before `box` changes and call what it gives after: each button that moved starts its second again.
export function steady(box) {
  const at = () => (watcher ? [...box.querySelectorAll("button")].filter((b) => since.has(b)).map((b) => [b, b.getBoundingClientRect()]) : []);
  const was = new Map(at());
  return () => {
    for (const [b, r] of at()) {
      const old = was.get(b);
      if (old && (Math.abs(old.top - r.top) > 1 || Math.abs(old.left - r.left) > 1)) start(b, now());
    }
  };
}
