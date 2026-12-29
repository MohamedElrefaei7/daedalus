// A prompt's buttons and the tab's title (commit 14c), as plain functions `node --test` checks without a DOM.

// ★ A check-in panel offers exactly its confirm's choices, in the confirm's order. A label only names a choice;
// it never adds one (a config check-in has no Accept).
export const LABELS = {
  checkin: { c: "Continue", r: "Redirect", s: "Stop" },
  satisfied: { a: "Accept as satisfied", r: "Redirect", s: "Stop" },
  merge: { y: "Add it anyway", n: "Don't add it" },
  question: { own: "Answer in my own words" },
};

export function choiceButtons(panel, choices) {
  const names = LABELS[panel] || {};
  return (choices || []).map((c) => ({ value: c, label: names[c] || c }));
}

// The tab title while a check-in waits unseen: a ● prefix (no browser notifications).
export function titleWithBadge(base, unseen) {
  return unseen ? `● ${base}` : base;
}
