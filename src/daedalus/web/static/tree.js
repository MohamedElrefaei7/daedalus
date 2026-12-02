// The context panel's logic (commit 14b), as plain functions the page calls, so `node --test` checks it without a
// DOM. ★ The server decides: it re-checks every entry, and it does the expansion itself (/context rm), checking that
// the new set stands for exactly the old one minus what was unchecked. These functions only show the state and
// choose the command to send.
//
// Entries are the active set's {kind, path}: a note "vault:rel.md"; code "rel/path.py", a folder "rel/dir/".
// Tree nodes are {kind: "note" | "file" | "dir", path, tracked, checkable}; a vault folder's path is "vault:dir/".

const isCodeDir = (e) => e.kind === "code" && e.path.endsWith("/");

// "checked" (an entry itself), "inherited" (inside a checked folder), "indeterminate" (a folder with some of its
// contents in the set), "unchecked", or "disabled" (secrets, the shared vault, a vault folder: never checkable).
export function nodeState(entries, node) {
  if (node.kind === "note") {
    if (entries.some((e) => e.kind === "note" && e.path === node.path)) return "checked";
    return node.checkable ? "unchecked" : "disabled";
  }
  if (node.kind === "dir" && node.path.includes(":")) {
    // A vault folder: a set holds notes, never note folders. It shows whether some of its notes are in.
    return entries.some((e) => e.kind === "note" && e.path.startsWith(node.path)) ? "indeterminate" : "disabled";
  }
  if (entries.some((e) => e.kind === "code" && e.path === node.path)) return "checked";
  if (!node.checkable) return "disabled"; // ★ secrets: shown, never checkable, and never inside a folder entry
  const covered = entries.some((e) => isCodeDir(e) && node.path.startsWith(e.path) && node.path !== e.path);
  if (covered && (node.kind === "dir" || node.tracked !== false)) return "inherited"; // folder entries: tracked files
  if (node.kind === "dir" && entries.some((e) => e.kind === "code" && e.path.startsWith(node.path))) {
    return "indeterminate";
  }
  return "unchecked";
}

// What a click on a node's checkbox sends: an action for the server, or null when the box can't change.
export function toggle(entries, node, withCode = false) {
  const state = nodeState(entries, node);
  if (state === "disabled") return null;
  if (state === "checked" || state === "inherited") {
    // ★ Unchecking inside a checked folder is one command; the server expands the folder entry so that
    // everything else stays in the set.
    return { name: "context_rm", args: { paths: [node.path] } };
  }
  const args = { paths: [node.path] };
  if (withCode && node.kind === "note") args.with_code = true;
  return { name: "context_add", args };
}

// The set after unchecking `target` inside a checked folder, as the server will make it: every folder entry that
// covers it is replaced by its children at each level down to `target`, `target` left out. `children(dir)` lists a
// folder's children (files, and folders ending in "/"). The page shows this while the server works.
export function expand(entries, target, children) {
  let out = entries.slice();
  for (;;) {
    const cover = out.find((e) => e.kind === "code" && (e.path === target || (isCodeDir(e) && target.startsWith(e.path))));
    if (!cover) return out;
    out = out.filter((e) => e !== cover);
    if (cover.path === target) continue;
    let level = cover.path;
    while (target.startsWith(level) && target !== level) {
      const rest = target.slice(level.length);
      const slash = rest.indexOf("/");
      const here = slash >= 0 ? level + rest.slice(0, slash + 1) : target;
      for (const kid of children(level)) {
        if (kid !== here && !out.some((e) => e.kind === "code" && e.path === kid)) out.push({ kind: "code", path: kid });
      }
      if (!here.endsWith("/")) break;
      level = here;
    }
  }
}

// The tree filter: the loaded paths whose name contains the text (case-insensitive), plus every folder above them,
// so a match is never hidden inside a collapsed parent.
export function visible(paths, text) {
  const q = (text || "").trim().toLowerCase();
  if (!q) return new Set(paths);
  const out = new Set();
  for (const p of paths) {
    const bare = p.includes(":") ? p.slice(p.indexOf(":") + 1) : p;
    if (!bare.toLowerCase().includes(q)) continue;
    out.add(p);
    const prefix = p.includes(":") ? p.slice(0, p.indexOf(":") + 1) : "";
    const parts = bare.replace(/\/$/, "").split("/");
    for (let i = 1; i < parts.length; i++) out.add(prefix + parts.slice(0, i).join("/") + "/");
  }
  return out;
}

// "≈ 1,234 tokens": characters ÷ 4, always marked ≈.
export function approx(tokens) {
  return `≈ ${Number(tokens || 0).toLocaleString("en-US")} tokens`;
}
