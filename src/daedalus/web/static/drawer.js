// The drawer: a note, read-only (commit 14b; its own file since 17b, for both pages). ★ Its HTML is the server's:
// rendered with the same settings as model output, no raw HTML, safe links only.
export function initDrawer({ doc, win, api }) {
  const $ = (id) => doc.getElementById(id);
  const els = { drawer: $("drawer"), title: $("drawer-title"), body: $("drawer-body"), obsidian: $("drawer-obsidian"), close: $("drawer-close") };
  let obsidianUrl = null;
  const say = (cls, text) => {
    const p = doc.createElement("p");
    p.className = cls;
    p.textContent = text;
    els.body.replaceChildren(p);
  };

  async function openNote(ref, url = `/api/note?ref=${encodeURIComponent(ref)}`) {
    els.drawer.hidden = false;
    els.title.textContent = ref;
    say("muted", "loading…");
    obsidianUrl = null;
    try {
      const n = await api(url);
      els.title.textContent = n.ref;
      // Commit 16d: the open note is a reference container; DeepSeek fetches it with read_note.
      Object.assign(els.body.dataset, { refKind: "note", refId: n.ref, refTitle: n.ref });
      els.body.innerHTML = n.html; // server-rendered, like model output: no raw HTML, safe links only
      obsidianUrl = n.obsidian;
    } catch (e) {
      say("error", String(e.message || e));
    }
    els.obsidian.disabled = !obsidianUrl;
  }
  els.close.addEventListener("click", () => { els.drawer.hidden = true; });
  els.obsidian.addEventListener("click", () => {
    // ★ Only this button uses the obsidian: scheme, and only for a path the server named.
    if (obsidianUrl && obsidianUrl.startsWith("obsidian://open?path=")) win.location.href = obsidianUrl;
  });
  doc.addEventListener("click", (e) => {
    const a = e.target.closest ? e.target.closest(".wikilink") : null;
    if (!a || !a.dataset.link) return;
    e.preventDefault();
    openNote(a.dataset.link);
  });
  return openNote;
}
