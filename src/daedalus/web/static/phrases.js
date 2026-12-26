// What the agents are doing, in the top bar: "2 of 5 agents carving marble" (commit 22.0).
//
// ★ This list is Mohamed's to edit: one phrase a line. The page picks from it at random, never the same one twice in a row.
export const PHRASES = [
  "chipping away",
  "laying bricks",
  "mixing mortar",
  "carving marble",
  "raising scaffolding",
  "setting the keystone",
  "squaring the corners",
  "polishing stone",
  "digging foundations",
  "hoisting beams",
  "fluting columns",
  "checking the plumb line",
  "gilding the dome",
  "dressing stone",
  "casting bronze",
  "building arches",
  "measuring twice",
  "vaulting the ceiling",
  "unrolling blueprints",
  "sweeping up dust",
  "chiseling the nose",
  "adding a turn to the labyrinth",
  "waxing the wings",
  "extractinating",
];
export const EVERY_MS = 20000;

// Any phrase but the one showing.
export function another(now, random = Math.random, list = PHRASES) {
  const rest = list.filter((p) => p !== now);
  return rest.length ? rest[Math.min(rest.length - 1, Math.floor(random() * rest.length))] : now;
}

// ★ `show` gets the numbers as they are now, inside whatever phrase is showing. `hear` gets the count alone, in the
// server's words, and only when it changes: a screen reader never hears a phrase.
export function createCount({ show, hear, random = Math.random, every = setInterval, stop = clearInterval }) {
  let phrase = another("", random);
  let numbers = "";
  let heard = "";
  let timer = null;
  let on = false;
  const paint = () => { if (numbers) show(`${numbers} ${phrase}`); };
  const next = () => {
    phrase = another(phrase, random);
    paint();
  };
  const begin = () => {
    if (timer !== null) stop(timer);
    next();
    timer = every(() => {
      if (on) next();
      else {
        stop(timer);
        timer = null;
      }
    }, EVERY_MS);
  };
  return {
    set(count, said) {
      if (count !== numbers) {
        numbers = count;
        paint();
      }
      if (said !== heard) hear(heard = said);
    },
    // A run started: a new phrase now, and one about every 20 seconds until nothing runs.
    start: begin,
    working(now) {
      on = now;
      if (on && timer === null) begin();
    },
  };
}
