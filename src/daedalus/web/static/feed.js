// The activity feed on the page (commit 17b): which actions the graph shows, and which windows have something new.
import { createSlots } from "./slots.js";

// Thinking and bookkeeping have no place in the graph; everything else with a target does.
export const drawn = (e) => !!e.target && e.kind !== "say" && e.kind !== "state";

export function createFeed(now) {
  let slots = new Map(); // by agent
  let said = 0;

  const of = (agent) => {
    if (!slots.has(agent)) slots.set(agent, createSlots(now));
    return slots.get(agent);
  };

  return {
    of,
    // ★ `refresh` names every agent with an event, whether or not the graph has time for it: a window never misses one.
    // (`all`: something was said, with no event to say by whom.)
    apply(m) {
      const out = { refresh: new Set(), all: false, skipped: [] };
      if (m.snapshot) slots = new Map();
      const start = (e) => {
        if (drawn(e)) {
          out.skipped.push(...of(e.agent).start({ span: e.span, kind: e.kind, target: e.target, target_kind: e.target_kind }));
        }
      };
      for (const e of m.snapshot ? m.open : m.events) {
        out.refresh.add(e.agent);
        if (e.target_kind === "agent") out.refresh.add(e.target); // a message is in both agents' windows
        if (e.phase === "start") start(e);
        else of(e.agent).end(e.span);
      }
      out.all = m.snapshot || m.said > said;
      said = m.said;
      return out;
    },
    settle: () => [...slots.values()].map((s) => s.settle()).some(Boolean),
    due() {
      const left = [...slots.values()].map((s) => s.due()).filter((d) => d !== null);
      return left.length ? Math.min(...left) : null;
    },
  };
}
