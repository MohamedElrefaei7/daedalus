// The launch token's handoff (commit 14a). The URL carries it once, in the fragment (#t=…), which the browser
// never sends to the server. It moves to sessionStorage (this tab only) and the URL is cleared at once.
export const KEY = "daedalus-token";
export const CHANNEL = "daedalus-token";
// The launch token is 32 bytes from `secrets`, base64url: exactly 43 characters. Nothing else is a token (14c A2).
const FRAGMENT = /^#t=([A-Za-z0-9_-]{43})$/;
const TOKEN = /^[A-Za-z0-9_-]{43}$/;

// An answer counts only with exactly the expected shape: {type: "token", token: <43 base64url characters>}.
export function validAnswer(data) {
  return !!data && typeof data === "object" && !Array.isArray(data) && Object.keys(data).sort().join() === "token,type" &&
    data.type === "token" && typeof data.token === "string" && TOKEN.test(data.token);
}

export function takeToken(loc, storage, history) {
  const m = FRAGMENT.exec(loc.hash || "");
  if (m) {
    storage.setItem(KEY, m[1]);
    history.replaceState(null, "", loc.pathname + (loc.search || ""));
    return m[1];
  }
  return storage.getItem(KEY);
}

// A tab opened without the fragment (a bookmark, a typed address, the address bar copied) asks the tabs already open
// for the token (commit 14b, after Mohamed's live check). BroadcastChannel only reaches same-origin pages, and this
// origin (127.0.0.1:<this launch's port>) serves nothing but this page under a CSP that allows only its own scripts,
// so the token goes no further than sessionStorage already lets it. Nothing is persisted.

// Answer other tabs' requests with this tab's token.
export function shareToken(channel, token) {
  channel.onmessage = (e) => {
    if (e.data && e.data.type === "need-token" && token) channel.postMessage({ type: "token", token });
  };
}

// Ask the open tabs for the token; null if none answers within `ms`. The answer is stored like a fragment's.
export function askForToken(channel, storage, ms = 600) {
  return new Promise((resolve) => {
    const timer = setTimeout(() => { channel.onmessage = null; resolve(null); }, ms);
    channel.onmessage = (e) => {
      if (!validAnswer(e.data)) return; // anything else is ignored, the same as no answer
      clearTimeout(timer);
      channel.onmessage = null;
      storage.setItem(KEY, e.data.token);
      resolve(e.data.token);
    };
    channel.postMessage({ type: "need-token" });
  });
}
