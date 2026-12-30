// The page's start-up (commit 14c A1, A3): find the token, open the socket, authenticate. Nothing else.
//
// ★ The page acts on nothing in its URL except the token. Any site can open a window on
// http://127.0.0.1:<port>/<any path>?<anything>#<anything>, and with the token handoff that window gets a token and a
// read-only session. So start-up consumes only `#t=`, sends only `auth` (never take_over), and leaves everything
// else in the URL alone. A future deep link may open a view; it must never act.
import { KEY, askForToken, shareToken, takeToken } from "./token.js";

export const V = 1;

export function authMessage(token, takeOver = false) {
  return { v: V, type: "auth", token, take_over: takeOver === true };
}

// What the page says when its connection ended (commit 26.0). ★ Every launch has its own token and its own address, so a page from before a
// restart can't come back: then it says what to do, and has no button that does nothing. `opened`: whether this connection ever stood.
export function whyClosed({ opened, code }) {
  if (code === 4409) return { text: "Another tab took over this session.", again: true };
  if (code === 4401) return { text: "Not authorized: asking the other open tabs for the token…", again: false };
  if (!opened) return { text: OLD_PAGE, again: false };
  return { text: "The connection to Daedalus ended.", again: true };
}
export const OLD_PAGE = "Daedalus isn't running here any more, so this page is an old one. Start it again with daedalus ui, and use the page it opens. Nothing was lost.";

// `makeSocket()` opens a WebSocket; `onSocket(ws)` attaches the page's handlers; `onNoToken()` shows the banner.
export function createSession({ loc, storage, history, channel, makeSocket, onSocket, onNoToken, askMs = 600 }) {
  let token = takeToken(loc, storage, history);
  let ws = null;
  let retried = false;

  function open(takeOver) {
    const sock = makeSocket();
    ws = sock;
    sock.addEventListener("open", () => sock.send(JSON.stringify(authMessage(token, takeOver))));
    sock.addEventListener("close", async (e) => {
      // A3: a token the server refuses (a bogus #t=, a stale one) is dropped once, and the handoff is tried.
      if (e.code !== 4401 || retried || sock !== ws) return;
      retried = true;
      storage.removeItem(KEY);
      token = null;
      shareToken(channel, null);
      token = await askForToken(channel, storage, askMs);
      shareToken(channel, token);
      if (token) open(false);
      else onNoToken();
    });
    onSocket(sock);
    return sock;
  }

  return {
    token: () => token,
    async start() {
      if (!token) token = await askForToken(channel, storage, askMs); // from a tab already open
      shareToken(channel, token); // and this tab answers the next one
      if (!token) {
        onNoToken();
        return null;
      }
      return open(false); // ★ start-up never takes over
    },
    // ★ take_over only from a real click on Take over: a script-made event (isTrusted false) can't.
    takeOver(event) {
      if (!event || event.isTrusted !== true || !token) return null;
      retried = false; // ★ his press is a new try: a token that's refused is asked for again, or he's told
      if (ws) ws.close();
      return open(true);
    },
  };
}
