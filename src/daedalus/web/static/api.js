// What the page reads from the server. ★ An answer about another project than the one that's open is never shown (commit 26.0): he may have
// switched while it was on its way, and then it's asked again, for the project that's open now.
export const HEADER = "x-daedalus-project";
const TRIES = 20;

export function createApi({ fetch, token, project, wait = (ms) => new Promise((r) => setTimeout(r, ms)) }) {
  return async function api(path) {
    for (let n = 0; ; n += 1) {
      const r = await fetch(path, { headers: { Authorization: `Bearer ${token()}` } });
      const body = await r.json().catch(() => ({}));
      const of = r.headers.get(HEADER);
      if (of !== null && project() !== null && decodeURIComponent(of) !== project()) {
        if (n >= TRIES) throw new Error("The project changed. Try again.");
        await wait(100); // the page hears of the switch in a moment, or has already
        continue;
      }
      if (!r.ok) throw new Error(body.error || `${r.status}`);
      return body;
    }
  };
}
