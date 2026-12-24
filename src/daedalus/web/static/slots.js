// What an agent's arrows show, and for how long (commit 17b; one arrow per open action since 18.0). Pure, with an
// injected clock.
//
// ★ Every action stays visible for at least MIN_MS, however fast it was. It takes a free slot, up to turn.js's MAX, or
// waits its turn; with more than MAX_WAITING waiting, the graph skips ahead to the newest one and lights the skipped files
// briefly. Only the graph skips: the windows read the feed's file, which has every action.
import { MAX } from "./turn.js";

export const MIN_MS = 1200;
export const MAX_WAITING = 5;

export function createSlots(now) {
  const slots = Array(MAX).fill(null); // commit 18.0: an arrow each
  let queue = [];

  const over = (a) => a.ended && now() - a.shownAt >= MIN_MS;

  // Free what has been shown long enough, and show what waits. True if anything changed.
  function settle() {
    let changed = false;
    for (let i = 0; i < slots.length; i += 1) {
      if (slots[i] && over(slots[i])) {
        slots[i] = null;
        changed = true;
      }
      if (!slots[i] && queue.length) {
        slots[i] = Object.assign(queue.shift(), { shownAt: now() });
        changed = true;
      }
    }
    return changed;
  }

  return {
    settle,
    // Returns the actions skipped to catch up.
    start(act) {
      queue.push({ ...act, ended: false, shownAt: null });
      settle();
      return queue.length > MAX_WAITING ? queue.splice(0, queue.length - 1) : [];
    },
    end(span) {
      for (const a of [...slots, ...queue]) if (a && a.span === span) a.ended = true;
      settle();
    },
    view: () => slots.filter(Boolean),
    waiting: () => queue.length,
    // Milliseconds until settle() has something to do, or null when only a new event can change anything.
    due() {
      const left = slots.filter((a) => a && a.ended).map((a) => Math.max(0, MIN_MS - (now() - a.shownAt)));
      return left.length ? Math.min(...left) : null;
    },
  };
}
