// The runs panel's logic (commit 14c), as plain functions the page calls, so `node --test` checks it without a DOM.
// The server decides everything: these only choose what to show and which buttons a prompt gets.

// ★ A check-in panel offers exactly its confirm's choices, in the confirm's order. A label only names a choice;
// it never adds one (a config check-in has no Accept).
export const LABELS = {
  checkin: { c: "Continue", r: "Redirect", s: "Stop" },
  satisfied: { a: "Accept as satisfied", s: "Stop" },
  merge: { y: "Merge anyway", n: "Don't merge" },
};

export function choiceButtons(panel, choices) {
  const names = LABELS[panel] || {};
  return (choices || []).map((c) => ({ value: c, label: names[c] || c }));
}

// The tab title while a check-in waits unseen: a ● prefix (no browser notifications).
export function titleWithBadge(base, unseen) {
  return unseen ? `● ${base}` : base;
}

// What a run card offers: Resume for a resumable stop (disabled, with why, when the server would refuse), and for
// a failure, no button and the way forward.
export function runOffers(run) {
  if (run.closed) return { resume: false, note: `merged at ${String(run.merged_sha || "").slice(0, 7)}; closed` };
  if (run.failed) return { resume: false, note: `${run.stop_reason || "failed"}: revise the plan to go further` };
  if (run.elsewhere) return { resume: false, note: "running in another process (state only)" };
  if (run.resumable) {
    // A held check-in is still an open question (commit 15 A): Resume asks it again before anything runs.
    const hint = run.stop_reason === "checkin" ? "held at a check-in: Resume asks it again" : null;
    return { resume: true, blocked: run.resume_blocked || null, hint };
  }
  return { resume: false, note: null };
}

// Drop: a merged branch needs one confirmation; unmerged work needs its branch name typed exactly.
export function dropEnabled(worktree, typed) {
  if (!worktree.needs_force) return true;
  return typeof typed === "string" && typed.trim() === worktree.branch;
}

// The guards table's rows: [label, value, held (true, false, or null for "not judged")].
export function guardRows(t, guards = []) {
  const held = (name) => {
    const g = guards.find((x) => x.name === name);
    return g ? g.held : null;
  };
  const pair = (now, base) => (now === null || now === undefined ? "—" : `${now}`) +
    (base === null || base === undefined ? "" : ` (baseline ${base})`);
  return [
    ["done_when", `${t.done_when} → exit ${t.exit_code ?? "—"}${t.timed_out ? " (timed out)" : ""}`, t.exit_code === 0],
    ["done_when baseline", t.baseline || "—", null],
    ["whole suite", (t.suite || "not listed") + (t.missing_node_ids && t.missing_node_ids.length
      ? ` · missing: ${t.missing_node_ids.join(", ")}` : ""), held("suite")],
    ["collected", pair(t.collected?.[0], t.collected?.[1]), held("collected")],
    ["skipped", pair(t.skipped?.[0], t.skipped?.[1]), held("skipped")],
    ["xfailed", pair(t.xfailed?.[0], t.xfailed?.[1]), held("xfailed")],
    ["protected", t.protected_changed && t.protected_changed.length ? `changed: ${t.protected_changed.join(", ")}`
      : (t.protected && t.protected.length ? `unchanged: ${t.protected.join(", ")}` : "none set"), held("protected")],
    ["red test", t.red_test || "—", null],
    ["counterfactual", t.counterfactual || "not run", held("counterfactual")],
  ];
}
