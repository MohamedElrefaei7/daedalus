// Where an action points (commit 17b): the feed's target, found among what the server's graph draws. Pure.

export function indexGraph(graph) {
  const files = new Map();
  const folders = new Map();
  for (const f of graph.folders) {
    folders.set(f.id, f);
    for (const file of f.files) files.set(file.id, { ...file, folder: f.id });
  }
  return { project: graph.project, files, folders, graph };
}

// The folder with this id, one inside it, or the nearest one above it. Never a guess in another vault.
export function folderFor(ix, id) {
  if (ix.folders.has(id)) return id;
  const vault = id.includes(":") ? id.slice(0, id.indexOf(":") + 1) : "";
  const ids = [...ix.folders.keys()].filter((f) => (vault ? f.startsWith(vault) : !f.includes(":")));
  if (id !== "./" && id !== vault) {
    const inside = ids.find((f) => f.startsWith(id));
    if (inside) return inside;
    const parts = id.slice(vault.length).split("/").filter(Boolean);
    while (parts.pop() && parts.length) {
      const up = `${vault}${parts.join("/")}/`;
      if (ix.folders.has(up)) return up;
    }
  }
  return ix.folders.has(vault || "./") ? vault || "./" : ids[0] || null;
}

const folderOf = (file) => {
  const vault = file.includes(":") ? file.slice(0, file.indexOf(":") + 1) : "";
  const rel = file.slice(vault.length);
  return rel.includes("/") ? `${vault}${rel.slice(0, rel.lastIndexOf("/") + 1)}` : vault || "./";
};

// {file, folder}, {folder}, {you: true}, {agent} or null. `unknown`: a file the graph hasn't got yet.
export function resolve(ix, act) {
  const { target, target_kind: kind } = act;
  const at = (id) => ({ file: id, folder: ix.files.get(id).folder });
  const folder = (id) => {
    const f = folderFor(ix, id);
    return f ? { folder: f } : null;
  };
  if (!target || target.startsWith("(")) return null;
  if (kind === "agent") return target === "mohamed" ? { you: true } : { agent: target };
  if (kind === "file" || kind === "note") {
    if (ix.files.has(target)) return at(target);
    if (kind === "note" && !target.endsWith(".md")) { // a bare link, as the agent wrote it
      const stem = target.slice(target.lastIndexOf("/") + 1);
      const found = [...ix.files.values()].find((f) => f.note && f.name === stem);
      return found ? at(found.id) : folder(`${ix.project}:`);
    }
    const near = folder(folderOf(target));
    return near && { ...near, unknown: true };
  }
  if (kind === "plan") {
    const stem = `${ix.project}:plans/${target.replace(/^plans\//, "").replace(/\.md$/, "")}`;
    const versions = [...ix.files.keys()].filter((f) => f === `${stem}.md` || f.startsWith(`${stem}-v`)).sort();
    return versions.length ? at(versions[versions.length - 1]) : folder(`${ix.project}:plans/`);
  }
  if (kind === "command") {
    for (const word of target.split(/\s+/)) {
      const path = word.split("::")[0].replace(/\/$/, "");
      if (ix.files.has(path)) return at(path);
      if (path && ix.folders.has(`${path}/`)) return { folder: `${path}/` };
    }
    return folder(ix.folders.has("tests/") ? "tests/" : "./");
  }
  if (target === "." || target === "") return folder("./");
  return folder(target.endsWith("/") || target.endsWith(":") ? target : `${target}/`);
}
