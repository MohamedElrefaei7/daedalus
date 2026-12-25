// The drawer: a note, read-only (commit 14b; its own file since 17b, for both pages). ★ Its HTML is the server's:
// rendered with the same settings as model output, no raw HTML, safe links only.
// ``mark(ref, seen)`` (commit 21): his Mark as checked, for a note an agent wrote or changed; ``seen`` says which text he was shown.
// ``undo(id)`` (commit 21c): takes back an agent's last write to the note.
export function initDrawer({ doc, win, api, mark = null, undo = null }) {
  const $ = (id) => doc.getElementById(id);
  const els = { drawer: $("drawer"), title: $("drawer-title"), body: $("drawer-body"), obsidian: $("drawer-obsidian"), close: $("drawer-close") };
  let obsidianUrl = null;
  let shown = null;
  const say = (cls, text) => {
    const p = doc.createElement("p");
    p.className = cls;
    p.textContent = text;
    els.body.replaceChildren(p);
  };

  function unchecked(n) {
    const box = $("drawer-unchecked");
    if (!box) return;
    box.replaceChildren();
    box.hidden = !n || !(n.unchecked || n.undo);
    if (box.hidden) return;
    const said = doc.createElement("p");
    said.textContent = n.unchecked ? n.unchecked.text : n.undo.text;
    box.append(said);
    const press = (label, run) => {
      const b = doc.createElement("button");
      b.type = "button";
      b.className = "btn";
      b.textContent = label;
      b.addEventListener("click", (e) => { if (e.isTrusted && run()) b.disabled = true; });
      box.append(b);
    };
    if (mark && n.unchecked) press(n.unchecked.button, () => mark(n.ref, n.unchecked.seen));
    if (undo && n.undo) press(n.undo.button, () => undo(n.undo.id));
  }

  async function openNote(ref, url = `/api/note?ref=${encodeURIComponent(ref)}`) {
    shown = [ref, url];
    els.drawer.hidden = false;
    els.title.textContent = ref;
    say("muted", "loading…");
    obsidianUrl = null;
    unchecked(null);
    try {
      const n = await api(url);
      els.title.textContent = n.ref;
      // Commit 16d: the open note is a reference container; DeepSeek fetches it with read_note.
      Object.assign(els.body.dataset, { refKind: n.kind || "note", refId: n.ref, refTitle: n.title || n.ref });
      els.body.innerHTML = n.html; // server-rendered, like model output: no raw HTML, safe links only
      obsidianUrl = n.obsidian;
      unchecked(n);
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
  openNote.told = (text) => { // how what he pressed here went, when it didn't work
    const box = $("drawer-unchecked");
    if (els.drawer.hidden || !box) return;
    const p = doc.createElement("p");
    p.className = "warn";
    p.textContent = text;
    box.hidden = false;
    box.replaceChildren(p);
  };
  openNote.again = () => { return shown && !els.drawer.hidden ? openNote(...shown) : null; }; // as it is now, or why it isn't there
  return openNote;
}
