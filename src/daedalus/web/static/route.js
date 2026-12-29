// Which view an address names (commit 20a). ★ An address opens a view and does nothing else: only the path is read, never
// the query or the fragment (the token is boot.js's), so no link can start, approve or change anything.
const PLAN = /^\/plans\/([A-Za-z0-9][A-Za-z0-9_-]{0,90})\/?$/;

export function route(pathname) {
  const plan = PLAN.exec(pathname);
  if (plan) return { view: "plan", ref: plan[1] };
  if (/^\/versions\/?$/.test(pathname)) return { view: "versions" };
  return /^\/plans\/?$/.test(pathname) ? { view: "plans" } : { view: "work" };
}

export const planPath = (ref) => `/plans/${ref}`;
