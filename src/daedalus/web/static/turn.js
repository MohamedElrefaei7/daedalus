// How an agent's two arrows turn (commit 17b). Pure, so `node --test` checks it. Angles are in degrees, screen-wise
// (0 is right, 90 is down). At rotation 0 arrow 0 points at -45 and arrow 1 straight across from it, at 135.

// The angle that means `to` and is closest to `from`: always the short way round.
export const near = (from, to) => from + ((((to - from) % 360) + 540) % 360) - 180;
const cost = (from, to) => Math.abs(near(from, to) - from);
// The rotation that points arrow `i` at `angle`.
export const want = (i, angle) => angle + (i ? -135 : 45);

export const NEST_UNDER = 75; // two targets closer than this: the second arrow slides outward, so they nest
export const NEST_PUSH = 13;

// `rot`: both arrows' rotations now. `angles`: where the agent's 0, 1 or 2 actions are.
// Returns the new rotations, which arrow took each action, and how far each arrow slides out.
export function turn(rot, angles) {
  const r = [...rot];
  const push = [0, 0];
  if (!angles.length) {
    r[1] = near(r[1], r[0]); // idle: straight across from each other
    return { rot: r, arrow: [], push };
  }
  if (angles.length === 1) {
    const i = cost(r[1], want(1, angles[0])) < cost(r[0], want(0, angles[0])) ? 1 : 0;
    r[i] = near(r[i], want(i, angles[0]));
    r[1 - i] = near(r[1 - i], r[i]); // the other sits directly across
    return { rot: r, arrow: [i], push };
  }
  const both = (i) => cost(r[i], want(i, angles[0])) + cost(r[1 - i], want(1 - i, angles[1]));
  const i = both(1) < both(0) ? 1 : 0;
  r[i] = near(r[i], want(i, angles[0]));
  r[1 - i] = near(r[1 - i], want(1 - i, angles[1]));
  if (cost(angles[0], angles[1]) < NEST_UNDER) push[1 - i] = NEST_PUSH;
  return { rot: r, arrow: [i, 1 - i], push };
}
