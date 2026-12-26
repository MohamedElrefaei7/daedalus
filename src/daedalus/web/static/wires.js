// The graph's lines (commit 22.0): which there are, and what each runs between. Pure.
//
// ★ Two agents have one line between them, however they talk: whoever asks, both have an arrow on it. The asked one points
// back at the asker for as long as the question is open, and that arrow takes a place like any other action's.
import { MAX } from "./turn.js";

export const pair = (a, b) => [a, b].sort().join("~");
const at = (slug) => `agent ${slug}`; // the arrow's key: one per agent it's talking to

// `own`: agent -> its open actions, [{key, colour, agent?: whom it talks to, …}]. Gives each agent its arrows and every line.
export function connect(own) {
  const acts = new Map();
  for (const [slug, list] of own) {
    const talks = new Map(); // asking and then waiting for the answer is one action to look at
    for (const x of list) if (x.agent && x.agent !== slug) talks.set(x.agent, { ...x, key: at(x.agent) });
    acts.set(slug, { talks, rest: list.filter((x) => !x.agent) });
  }
  for (const [slug, a] of acts) {
    for (const [to, x] of a.talks) {
      const other = acts.get(to);
      if (other && !x.back && !other.talks.has(slug)) other.talks.set(slug, { ...x, key: at(slug), agent: slug, back: true });
    }
  }
  const arrows = new Map([...acts].map(([slug, a]) => [slug, [...a.talks.values(), ...a.rest].slice(0, MAX)]));
  const wires = new Map();
  for (const [slug, list] of arrows) {
    for (const x of list) {
      if (!x.agent) wires.set(`${slug}>${x.key}`, { a: slug, aKey: x.key, act: x, colour: x.colour });
      else if (!wires.has(pair(slug, x.agent))) {
        const [a, b] = [slug, x.agent].sort();
        wires.set(pair(a, b), { a, b, aKey: at(b), bKey: at(a), colour: x.colour });
      }
    }
  }
  return { arrows, wires };
}
