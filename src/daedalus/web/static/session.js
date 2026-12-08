// Which controls a tab may use (commit 14b A1). Only the tab that holds the session acts: in any other tab (read-only,
// taken over, disconnected, or without the token) the input box, every action button and every action card are
// disabled, not just ignored by the server (which refuses them anyway). Commit 16a: no command completion.
export function controls({ role, ended, busy }) {
  const live = role === "live" && !ended;
  return {
    live,
    input: live, // the input box accepts typing
    send: live && !busy,
    stop: live && busy, // the stop button shows
    actions: live && !busy, // panel and sidebar buttons that run a command
  };
}
