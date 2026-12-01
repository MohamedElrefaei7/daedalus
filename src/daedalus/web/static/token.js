// The launch token's handoff (commit 14a). The URL carries it once, in the fragment (#t=…), which the browser
// never sends to the server. It moves to sessionStorage (this tab only) and the URL is cleared at once.
export const KEY = "daedalus-token";
const FRAGMENT = /^#t=([A-Za-z0-9_-]{16,})$/;

export function takeToken(loc, storage, history) {
  const m = FRAGMENT.exec(loc.hash || "");
  if (m) {
    storage.setItem(KEY, m[1]);
    history.replaceState(null, "", loc.pathname + (loc.search || ""));
    return m[1];
  }
  return storage.getItem(KEY);
}
