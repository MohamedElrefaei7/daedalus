// The panels (commit 14b): the context tree and set, Claude's reads, and the plans. ★ They change nothing
// themselves: every checkbox and button sends an `action` that the server runs as a slash command through the one
// registry. Everything shown is text (textContent), except the HTML the server rendered (a plan's body, a note,
// an action's output).
import { approx, expand, nodeState, toggle, visible } from "./tree.js";
import { changeLine, pickButton, pickMarks, pickTotals } from "./pick.js";

const $ = (id) => document.getElementById(id);
const ROOTS = [
  ["vault", "Vault", "the active project's notes"],
  ["code", "Code", "the project's checkout on main"],
  ["shared", "Shared", "the shared vault: always in scope, never in a set"],
];

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined && text !== null) e.textContent = String(text);
  return e;
}

function noteLink(target, label) {
  // A link the page opens in the drawer. Built with the DOM, so the target is never parsed as HTML.
  const a = el("a", "wikilink", label ?? target);
  a.href = "#";
  a.dataset.link = target.replace(/^\[\[|\]\]$/g, "");
  return a;
}

function age(iso) {
  if (!iso) return "";
  const s = (Date.now() - Date.parse(iso)) / 1000;
  if (!Number.isFinite(s)) return "";
  if (s < 90) return "just now";
  if (s < 5400) return `${Math.round(s / 60)} min ago`;
  if (s < 129600) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86400)} d ago`;
}

export function initPanels({ api, sendAction, canAct, askPicker }) {
  const els = {
    tabs: document.querySelectorAll("#tabs .tab"), badge: $("plans-badge"),
    tree: $("tree"), filter: $("tree-filter"), refresh: $("tree-refresh"),
    sets: $("sets"), setUse: $("set-use"), setName: $("set-name"), setSave: $("set-save"),
    total: $("ctx-total"), meter: $("ctx-meter"), warn: $("ctx-warn"), ctxResult: $("ctx-result"),
    reads: $("reads"), plansList: $("plans-list"), detail: $("plan-detail"),
    drawer: $("drawer"), drawerTitle: $("drawer-title"), drawerBody: $("drawer-body"),
    drawerObsidian: $("drawer-obsidian"), drawerClose: $("drawer-close"),
    picker: $("picker"), pickerInput: $("picker-input"), pickerAsk: $("picker-ask"), pickerLive: $("picker-live"),
    pickerHistory: $("picker-history"),
  };
  let reasons = new Map(); // entry path -> the picker's reason for it (shown on hover)
  let marks = new Map(); // the latest pick's changes, by path: the diff on the tree
  let pickerBusy = false;
  let entries = []; // the active set, from /api/context
  let pendingSet = null; // what the set will be once the server answers (shown meanwhile)
  const cache = new Map(); // "root:dir" -> children
  const open = new Set(); // "root:dir" of the opened folders, roots included
  let plansSeen = new Set(JSON.parse(sessionStorage.getItem("daedalus-plans-seen") || "[]"));
  let pendingIds = [];
  let currentPlan = null;
  let tab = "context";
  let obsidianUrl = null;
  let lastCan = null;

  // Tabs -------------------------------------------------------------------------------------------
  function showTab(name) {
    tab = name;
    for (const b of els.tabs) b.classList.toggle("active", b.dataset.tab === name);
    for (const pane of document.querySelectorAll(".tabpane")) pane.hidden = pane.id !== `tab-${name}`;
    if (name === "plans") {
      for (const id of pendingIds) plansSeen.add(id);
      sessionStorage.setItem("daedalus-plans-seen", JSON.stringify([...plansSeen]));
      badge();
      loadPlans();
    } else if (name === "reads") {
      loadReads();
    }
  }
  for (const b of els.tabs) b.addEventListener("click", () => showTab(b.dataset.tab));

  function badge() {
    const fresh = pendingIds.filter((id) => !plansSeen.has(id)).length;
    els.badge.hidden = fresh === 0;
    els.badge.textContent = fresh ? String(fresh) : "";
  }

  // The tree ---------------------------------------------------------------------------------------
  async function children(root, dir) {
    const key = `${root}:${dir}`;
    if (!cache.has(key)) {
      const r = await api(`/api/tree?root=${encodeURIComponent(root)}&dir=${encodeURIComponent(dir)}`);
      cache.set(key, r.children || []);
    }
    return cache.get(key);
  }

  function codeChildren(dir) {
    // What a folder entry stands for, one level down: tracked, checkable files and folders (the server agrees).
    return (cache.get(`code:${dir}`) || []).filter((n) => n.checkable && (n.kind === "dir" || n.tracked)).map((n) => n.path);
  }

  function loadedPaths(root) {
    const out = [];
    for (const [key, kids] of cache) {
      if (key.slice(0, key.indexOf(":")) === root) for (const n of kids) out.push(n.path);
    }
    return out;
  }

  function act(action) {
    if (!action || !canAct()) return;
    if (action.name === "context_rm") {
      const target = action.args.paths[0];
      if (!entries.some((e) => e.path === target)) pendingSet = expand(entries, target, codeChildren);
      else pendingSet = entries.filter((e) => e.path !== target);
    } else if (action.name === "context_add") {
      const kind = action.args.paths[0].includes(":") ? "note" : "code";
      pendingSet = [...entries, ...action.args.paths.map((path) => ({ kind, path }))];
    }
    sendAction(action.name, action.args);
    renderTree();
  }

  function row(root, node, depth, shown) {
    const set = pendingSet || entries;
    const wrap = el("div", "node");
    const line = el("div", `row depth-${Math.min(depth, 12)} kind-${node.kind}`);
    const key = `${root}:${node.kind === "dir" ? (root === "code" ? node.path : node.path.slice(node.path.indexOf(":") + 1)) : ""}`;
    if (node.kind === "dir") {
      const twisty = el("button", "twisty", open.has(key) ? "▾" : "▸");
      twisty.type = "button";
      twisty.title = open.has(key) ? "close" : "open";
      twisty.addEventListener("click", async () => {
        if (open.has(key)) open.delete(key);
        else {
          open.add(key);
          await children(root, key.slice(key.indexOf(":") + 1));
        }
        renderTree();
      });
      line.appendChild(twisty);
    } else {
      line.appendChild(el("span", "twisty"));
    }
    const state = root === "shared" ? "disabled" : nodeState(set, node);
    const box = document.createElement("input");
    box.type = "checkbox";
    box.checked = state === "checked" || state === "inherited";
    box.indeterminate = state === "indeterminate";
    box.disabled = state === "disabled" || !canAct();
    box.dataset.state = state;
    box.dataset.action = "";
    box.title = node.why || (state === "inherited" ? "in the set through its folder: unchecking keeps everything else" : "");
    box.addEventListener("change", () => act(toggle(set, node)));
    line.appendChild(box);
    const name = el("span", `name state-${state}`, node.name + (node.kind === "dir" ? "/" : ""));
    if (node.why) name.title = node.why;
    else if (reasons.has(node.path)) name.title = `why: ${reasons.get(node.path)}`;
    const mark = marks.get(node.path);
    if (mark) {
      line.classList.add(mark.cls); // ★ the picker's diff: added highlighted, removed struck through
      line.title = `${mark.op === "add" ? "added" : "removed"} by the picker: ${mark.reason}`;
    }
    if (node.kind === "note") {
      name.classList.add("wikilink");
      name.dataset.link = node.path;
    }
    if (node.tracked === false) name.title = "untracked: a folder entry stands for tracked files only";
    line.appendChild(name);
    line.appendChild(el("span", "size", approx(node.tokens)));
    if (node.kind === "note" && node.code && node.code.length && root !== "shared") {
      const withCode = el("button", "small", "check with code");
      withCode.type = "button";
      withCode.dataset.action = "";
      withCode.disabled = !canAct();
      withCode.title = "add this note and its code: paths (/context add --with-code)";
      withCode.addEventListener("click", () => act(toggle([], node, true)));
      line.appendChild(withCode);
    }
    wrap.appendChild(line);
    if (node.kind === "note" && node.code && node.code.length) {
      for (const c of node.code) {
        const link = el("div", `row depth-${Math.min(depth + 1, 12)} kind-codelink`);
        link.appendChild(el("span", "twisty", "↳"));
        const st = nodeState(set, { kind: "file", path: c.path, tracked: true, checkable: true });
        link.appendChild(el("span", `name state-${st}`, `code: ${c.path}${c.exists ? "" : " (doesn't exist yet)"}`));
        wrap.appendChild(link);
      }
    }
    if (node.kind === "dir" && open.has(key)) {
      const kids = cache.get(key) || [];
      for (const kid of kids) {
        if (shown && !shown.has(kid.path)) continue;
        wrap.appendChild(row(root, kid, depth + 1, shown));
      }
    }
    return wrap;
  }

  function renderTree() {
    const q = els.filter.value;
    els.tree.replaceChildren();
    for (const [root, label, hint] of ROOTS) {
      const shown = q.trim() ? visible(loadedPaths(root), q) : null; // filters what's loaded; open folders to search them
      const key = `${root}:`;
      const head = el("div", "root");
      const twisty = el("button", "twisty", open.has(key) ? "▾" : "▸");
      twisty.type = "button";
      twisty.addEventListener("click", async () => {
        if (open.has(key)) open.delete(key);
        else {
          open.add(key);
          await children(root, "");
        }
        renderTree();
      });
      head.append(twisty, el("span", "root-name", label), el("span", "hint", hint));
      els.tree.appendChild(head);
      if (!open.has(key)) continue;
      for (const kid of cache.get(key) || []) {
        if (shown && !shown.has(kid.path)) continue;
        els.tree.appendChild(row(root, kid, 1, shown));
      }
    }
  }

  els.filter.addEventListener("input", renderTree);
  els.refresh.addEventListener("click", () => refreshTree());

  async function refreshTree() {
    const keys = [...open];
    cache.clear();
    for (const key of keys) {
      const root = key.slice(0, key.indexOf(":"));
      try {
        await children(root, key.slice(key.indexOf(":") + 1));
      } catch {
        open.delete(key);
      }
    }
    renderTree();
  }

  // The set: the footer and the saved sets ---------------------------------------------------------
  async function loadContext() {
    const c = await api("/api/context");
    entries = c.entries.map((e) => ({ kind: e.kind, path: e.path }));
    reasons = new Map(c.entries.filter((e) => e.reason).map((e) => [e.path, e.reason]));
    pendingSet = null;
    els.total.textContent = `${c.entries.length} entr${c.entries.length === 1 ? "y" : "ies"} · ${approx(c.total_tokens)}` +
      ` · ${c.total_chars.toLocaleString("en-US")} chars` + (c.name ? ` · saved as ${c.name}${c.changed_since ? ", changed since" : ""}` : "");
    els.meter.max = c.soft_cap;
    els.meter.high = c.soft_cap * 0.8;
    els.meter.optimum = 0;
    els.meter.value = Math.min(c.total_chars, c.soft_cap);
    els.meter.title = `${c.total_chars.toLocaleString("en-US")} of the ${c.soft_cap.toLocaleString("en-US")}-character soft cap`;
    els.warn.hidden = !c.over;
    els.warn.textContent = c.over
      ? `⚠ ${c.total_chars.toLocaleString("en-US")} characters is above the soft cap of ${c.soft_cap.toLocaleString("en-US")} (context_soft_cap in daedalus.toml): every read_context call sends all of it.`
      : "";
    els.sets.replaceChildren();
    const none = el("option", "", c.saved.length ? "saved sets…" : "no saved sets");
    none.value = "";
    els.sets.appendChild(none);
    for (const s of c.saved) {
      const o = el("option", "", `${s.name} (${s.entries})${s.active ? " · loaded" : ""}`);
      o.value = s.name;
      els.sets.appendChild(o);
    }
    renderTree();
  }

  els.setUse.addEventListener("click", () => {
    if (els.sets.value) sendAction("context_use", { name: els.sets.value });
  });
  els.setSave.addEventListener("click", () => {
    const name = els.setName.value.trim();
    if (name) sendAction("context_save", { name });
  });

  // The picker (commit 16b): "What should Claude see?" ----------------------------------------------------
  els.picker.addEventListener("submit", (e) => {
    e.preventDefault();
    const text = els.pickerInput.value.trim();
    if (!text || pickerBusy || !canAct()) return;
    pickerBusy = true;
    els.pickerAsk.disabled = true;
    els.pickerLive.hidden = false;
    els.pickerLive.replaceChildren(el("div", "picker-request", text), el("div", "hint", "DeepSeek is looking…"));
    askPicker(text);
    els.pickerInput.value = "";
  });

  async function loadPicks() {
    const r = await api("/api/picks");
    marks = pickMarks(r.picks[0]);
    els.pickerHistory.replaceChildren();
    for (const [i, pk] of r.picks.entries()) {
      const box = el("div", `pick status-${pk.status}`);
      box.append(el("div", "picker-request", pk.request));
      if (pk.reply) box.append(el("div", "picker-reply", pk.reply));
      const list = el("ul", "pick-changes mono");
      for (const c of pk.changes) {
        const li = el("li", c.op === "add" ? "pick-add" : "pick-remove", changeLine(c));
        li.title = c.reason;
        list.append(li);
      }
      box.append(list, el("div", "pick-totals mono", pickTotals(pk, r.soft_cap_tokens)));
      const b = i === 0 ? pickButton(pk) : null; // only the latest pick can be undone or applied
      if (b) {
        const btn = el("button", "small", b.label);
        btn.type = "button";
        btn.dataset.action = "";
        btn.disabled = !canAct();
        btn.addEventListener("click", () => sendAction(b.name, b.args));
        box.append(btn);
      }
      els.pickerHistory.append(box);
    }
    renderTree();
  }

  // Reads ------------------------------------------------------------------------------------------------
  async function loadReads() {
    const r = await api("/api/reads");
    els.reads.replaceChildren();
    if (!r.window) {
      els.reads.appendChild(el("p", "muted", `Claude hasn't read anything in ${r.project} through daedalus-mcp yet.`));
      return;
    }
    const w = r.window;
    els.reads.appendChild(el("p", "muted", `window ${w.id} · from ${w.opened_by === "server_start" ? "the server starting" : "read_context"}, ${w.opened_at.slice(0, 19).replace("T", " ")} UTC · ${w.reads} reads${w.refused ? `, ${w.refused} refused` : ""}`));
    if (r.refused.length) {
      els.reads.appendChild(el("h3", "refused", `Refused (${r.refused.length}): nothing was read`));
      for (const x of r.refused) {
        const d = el("div", "read refused");
        d.append(el("div", "mono", `${x.tool} · ${x.target}`), el("div", "why", `refused: ${x.refusal}`));
        if (x.reason) d.appendChild(el("div", "muted", `reason given: ${x.reason}`));
        els.reads.appendChild(d);
      }
    }
    const outsideChars = r.outside.reduce((s, g) => s + g.chars, 0);
    els.reads.appendChild(el("h3", "outside", `Outside the set: ${r.outside.length} paths, ${outsideChars.toLocaleString("en-US")} chars (budget ${r.budget.toLocaleString("en-US")})`));
    for (const g of r.outside) {
      const d = el("div", "read outside");
      const head = el("div", "mono", `${g.chars.toLocaleString("en-US")} chars · ${g.tools.join("/")}${g.n > 1 ? ` ×${g.n}` : ""} · ${g.target}`);
      d.appendChild(head);
      for (const reason of g.reasons) d.appendChild(el("div", "why", `reason: ${reason}`));
      if (!g.in_set_now) {
        const b = el("button", "small", "Adopt");
        b.type = "button";
        b.dataset.action = "";
        b.disabled = !canAct();
        b.title = `add ${g.target} to the context set`;
        b.addEventListener("click", () => sendAction("context_add", { paths: [g.target] }));
        d.appendChild(b);
      } else {
        d.appendChild(el("span", "muted", " in the set now"));
      }
      els.reads.appendChild(d);
    }
    els.reads.appendChild(el("h3", "", `In the set: ${r.inside.length} paths`));
    for (const g of r.inside) els.reads.appendChild(el("div", "read mono", `${g.chars.toLocaleString("en-US")} chars · ${g.tools.join("/")} · ${g.target}`));
  }

  // Plans ------------------------------------------------------------------------------------------------
  async function loadPlans() {
    const all = await api("/api/plans");
    pendingIds = all.pending.map((p) => p.id);
    badge();
    els.plansList.replaceChildren();
    const groups = [["pending", "Pending"], ["approved", "Approved"], ["rejected", "Rejected, not yet revised"], ["closed", "Closed"]];
    for (const [key, title] of groups) {
      els.plansList.appendChild(el("h3", "", `${title} (${all[key].length})`));
      for (const p of all[key]) {
        const b = el("button", `plan-row status-${p.status}${currentPlan === (p.id || p.rel_path) ? " current" : ""}`);
        b.type = "button";
        const fresh = p.status === "pending" && !plansSeen.has(p.id);
        b.append(el("span", "slug", `${p.slug} v${p.version}`), el("span", "muted", ` ${p.source} · ${p.tasks} task${p.tasks === 1 ? "" : "s"} · `),
          el("span", p.new ? "new" : "muted", `${p.new} NEW`), el("span", "muted", ` · ${age(p.created)}`));
        if (fresh) b.appendChild(el("span", "badge", "new"));
        if (p.run) b.appendChild(el("span", "muted", ` · run ${p.run.status}${p.run.stop_reason ? ` (${p.run.stop_reason})` : ""}`));
        if (p.reason) b.appendChild(el("div", "why", `rejected: ${p.reason}`));
        b.addEventListener("click", () => showPlan(p.id || p.rel_path));
        els.plansList.appendChild(b);
      }
    }
    if (currentPlan) showPlan(currentPlan, true);
  }

  function section(title) {
    const s = el("section", "plan-section");
    s.appendChild(el("h3", "", title));
    els.detail.appendChild(s);
    return s;
  }

  async function showPlan(id, keepResult = false) {
    currentPlan = id;
    const d = await api(`/api/plan?id=${encodeURIComponent(id)}`);
    const result = keepResult ? els.detail.querySelector(".action-result") : null;
    els.detail.hidden = false;
    els.detail.replaceChildren();
    const head = el("div", "plan-head");
    head.append(el("h2", "", `${d.slug} v${d.version}`), el("span", `status status-${d.status}`, d.status),
      el("span", "muted", ` ${d.source}${d.created ? ` · ${age(d.created)}` : ""}${d.id ? ` · ${d.id}` : ""}`));
    els.detail.appendChild(head);
    const spec = el("div", "spec");
    spec.append("spec: ", noteLink(d.spec));
    if (d.supersedes) spec.append(" · supersedes ", noteLink(d.supersedes));
    els.detail.appendChild(spec);
    if (d.reason) els.detail.appendChild(el("div", "why", `rejected: ${d.reason}`));

    // 1. Decisions, NEW highlighted
    const dec = section(`Decisions (${d.decisions.length}; ${d.new} new)`);
    for (const x of d.decisions) {
      const card = el("div", `decision${x.new ? " new" : ""}`);
      const top = el("div", "");
      top.append(el("span", "category", x.category), el("span", "choice", ` ${x.choice}`));
      card.appendChild(top);
      const basis = el("div", "basis");
      if (x.new) basis.append(el("strong", "", "NEW"), " · binding once approved");
      else basis.append("cited ", noteLink(x.basis));
      card.appendChild(basis);
      card.appendChild(el("div", x.consequences ? "consequences" : "consequences muted", `Consequences: ${x.consequences || "Not stated"}`));
      dec.appendChild(card);
    }
    // 2. Tasks
    const tasks = section(`Tasks (${d.tasks.length})`);
    for (const t of d.tasks) {
      const card = el("div", "task");
      card.appendChild(el("div", "task-title", `${t.id}  ${t.summary}`));
      const dl = el("dl", "mono");
      const item = (k, v) => { if (v !== null && v !== undefined && v !== "") dl.append(el("dt", "", k), el("dd", "", v)); };
      item("files", t.files.join(", "));
      item("red test", t.red_test.join(", "));
      item("red note", t.red_test_note);
      item("done when", t.done_when);
      item("limits", `${t.max_iterations} iterations, $${Number(t.budget_usd).toFixed(2)}`);
      item("protected", t.protected.join(", "));
      card.appendChild(dl);
      tasks.appendChild(card);
    }
    // 3. Context used: outside first, then refused, then in the set
    const cu = d.context_used;
    const ctx = section("Context used");
    if (!cu.recorded && !cu.refused.length) ctx.appendChild(el("div", "muted", "none recorded"));
    for (const u of cu.outside) {
      const r = el("div", "read outside");
      r.append(el("div", "mono", `outside · ${u.target}`), el("div", "why", `reason: ${u.reason || "(none recorded)"}`));
      ctx.appendChild(r);
    }
    for (const u of cu.refused) {
      const r = el("div", "read refused");
      r.append(el("div", "mono", `refused · ${u.tool || "?"} · ${u.target}`), el("div", "why", `refused: ${u.refusal}`));
      ctx.appendChild(r);
    }
    for (const u of cu.inside) ctx.appendChild(el("div", "read mono", `in set · ${u.target}`));
    // 4. Changes from the previous version
    if (d.diff) {
      const ch = section(`Changes from v${d.version - 1}`);
      const pre = el("pre", "diff mono");
      for (const line of d.diff) pre.appendChild(el("div", `diff-${line.kind}`, line.text));
      ch.appendChild(pre);
    }
    // The body, rendered on the server
    if (d.body_html) {
      const body = el("section", "plan-section"); // the body brings its own heading
      els.detail.appendChild(body);
      const md = el("div", "md");
      md.innerHTML = d.body_html; // server-rendered: HTML off, links http/https/mailto, wikilinks for the drawer
      body.appendChild(md);
    }
    // Approve and reject
    if (d.status === "pending" && d.id) {
      const box = el("div", "approval");
      const label = el("label", "tick");
      const tick = document.createElement("input");
      tick.type = "checkbox";
      tick.id = "accept-tick";
      label.append(tick, d.new === 1 ? " I accept this 1 new decision as precedent"
        : d.new ? ` I accept these ${d.new} new decisions as precedent` : " Approve this plan");
      const approve = el("button", "", "Approve");
      approve.type = "button";
      approve.dataset.action = "";
      const sync = () => { approve.disabled = !tick.checked || !canAct(); };
      tick.addEventListener("change", sync);
      sync();
      approve.addEventListener("click", () => {
        if (!tick.checked) return;
        sendAction("approve", { plan: d.id, accept: true, new_decisions: d.new });
      });
      const reason = document.createElement("input");
      reason.type = "text";
      reason.placeholder = "reason for rejecting";
      reason.className = "reason";
      const reject = el("button", "danger", "Reject");
      reject.type = "button";
      reject.dataset.action = "";
      reject.disabled = !canAct();
      reject.addEventListener("click", () => {
        if (reason.value.trim()) sendAction("reject", { plan: d.id, reason: reason.value.trim() });
      });
      box.append(label, approve, el("div", "reject-row"));
      box.lastChild.append(reason, reject);
      els.detail.appendChild(box);
    }
    els.detail.appendChild(result || el("div", "action-result"));
  }

  // The drawer: a note, read-only ---------------------------------------------------------------------
  async function openNote(ref) {
    els.drawer.hidden = false;
    els.drawerTitle.textContent = ref;
    els.drawerBody.replaceChildren(el("p", "muted", "loading…"));
    obsidianUrl = null;
    try {
      const n = await api(`/api/note?ref=${encodeURIComponent(ref)}`);
      els.drawerTitle.textContent = n.ref;
      els.drawerBody.innerHTML = n.html; // server-rendered, like model output: no raw HTML, safe links only
      obsidianUrl = n.obsidian;
    } catch (e) {
      els.drawerBody.replaceChildren(el("p", "error", String(e.message || e)));
    }
    els.drawerObsidian.disabled = !obsidianUrl;
  }
  els.drawerClose.addEventListener("click", () => { els.drawer.hidden = true; });
  els.drawerObsidian.addEventListener("click", () => {
    // ★ Only this button uses the obsidian: scheme, and only for a path the server named.
    if (obsidianUrl && obsidianUrl.startsWith("obsidian://open?path=")) window.location.href = obsidianUrl;
  });
  document.addEventListener("click", (e) => {
    const a = e.target.closest ? e.target.closest(".wikilink") : null;
    if (!a || !a.dataset.link) return;
    e.preventDefault();
    openNote(a.dataset.link);
  });

  // From the server -----------------------------------------------------------------------------------
  function resultInto(target, m) {
    if (!target) return;
    target.className = `action-result ${m.ok ? "ok" : "failed"}`;
    target.innerHTML = m.html; // server-rendered output of the command
  }

  return {
    async onHello(m, projectChanged) {
      if (projectChanged) {
        cache.clear();
        open.clear();
        currentPlan = null;
        els.detail.hidden = true;
      }
      for (const r of await Promise.allSettled([loadContext(), loadPlans(), loadPicks()])) {
        if (r.status === "rejected") console.error("daedalus panel:", r.reason);
      }
      if (tab === "reads") loadReads();
    },
    onContextChanged: () => { loadContext(); if (tab === "reads") loadReads(); },
    onReadsChanged: () => { if (tab === "reads") loadReads(); },
    onPickerProgress(m) {
      const line = el("div", `tool ${m.ok ? "ok" : "refused"}`, m.label + (m.detail ? `  ✗ ${m.detail}` : ""));
      els.pickerLive.hidden = false;
      els.pickerLive.append(line);
    },
    async onPickerDone(m) {
      pickerBusy = false;
      els.pickerAsk.disabled = !canAct();
      els.pickerLive.hidden = true;
      els.pickerLive.replaceChildren();
      if (!m.pick) {
        els.ctxResult.className = `action-result ${m.ok ? "ok" : "failed"}`;
        els.ctxResult.textContent = m.text; // DeepSeek's words: text, never HTML
      }
      await loadContext();
      await loadPicks();
    },
    onPlansChanged(m) {
      pendingIds = m.pending;
      badge();
      if (tab === "plans") loadPlans();
    },
    onActionDone(m) {
      if (m.name === "approve" || m.name === "reject") {
        resultInto(els.detail.querySelector(".action-result"), m);
        loadPlans();
      } else {
        resultInto(els.ctxResult, m);
        if (!m.ok) { pendingSet = null; renderTree(); }
        if (m.name === "context_pick" || m.name === "context_undo") loadPicks();
        if (tab === "reads") loadReads();
      }
    },
    setEnabled() {
      // Every control is rebuilt from canAct(), so a tab that loses the session can't act from a stale button.
      const can = canAct();
      if (can === lastCan) return;
      lastCan = can;
      renderTree();
      if (currentPlan && !els.detail.hidden) showPlan(currentPlan, true).catch(() => {});
      if (tab === "reads") loadReads().catch(() => {});
      els.setUse.disabled = els.setSave.disabled = !canAct();
      els.pickerAsk.disabled = !canAct() || pickerBusy;
      loadPicks().catch(() => {});
    },
    openNote,
    showTab,
  };
}
