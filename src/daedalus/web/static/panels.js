// The panels (commit 14b): the context tree and set, Claude's reads, and the plans. ★ They change nothing
// themselves: every checkbox and button sends an `action` that the server runs as a slash command through the one
// registry. Everything shown is text (textContent), except the HTML the server rendered (a plan's body, a note,
// an action's output).
import { approx, expand, nodeState, toggle, visible } from "./tree.js";
import { changeLine, pickButton, pickMarks, pickTotals } from "./pick.js";
import { card, section, sentences, viewSource } from "./fold.js";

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

export function initPanels({ api, sendAction, canAct, askPicker }) {
  const els = {
    tabs: document.querySelectorAll("#tabs .tab"), badge: $("plans-badge"),
    tree: $("tree"), filter: $("tree-filter"), refresh: $("tree-refresh"),
    sets: $("sets"), setUse: $("set-use"), setName: $("set-name"), setSave: $("set-save"),
    total: $("ctx-total"), meter: $("ctx-meter"), warn: $("ctx-warn"), ctxResult: $("ctx-result"),
    reads: $("reads"), plansList: $("plans-list"),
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

  // Reads (commit 16c): grouped by read window, every sentence the server's ---------------------------------
  async function loadReads() {
    const r = await api("/api/reads");
    els.reads.replaceChildren();
    if (!r.windows.length) {
      els.reads.appendChild(el("p", "muted", r.empty_text));
      return;
    }
    for (const [i, w] of r.windows.entries()) {
      const c = card(document, { title: w.heading, summary: w.opened_at.slice(0, 16).replace("T", " ") + " UTC",
        pills: w.refused.length ? [`${w.refused.length} refused`] : [], ref: { kind: "read", id: w.id } }, (body) => {
        if (w.refused.length) body.append(sentences(document, w.refused, "warn")); // refused first, as a warning
        for (const o of w.outside) {
          const row = el("div", "read outside", o.text);
          row.dataset.refKind = "read";
          row.dataset.refId = o.target;
          if (!o.in_set_now) {
            const b = el("button", "small", "Adopt");
            b.type = "button";
            b.dataset.action = "";
            b.disabled = !canAct();
            b.title = `add ${o.target} to the context set`;
            b.addEventListener("click", () => sendAction("context_add", { paths: [o.target] }));
            row.append(" ", b);
          }
          body.append(row);
        }
        if (w.inside.length) {
          const s = section(document, { title: r.inside_title, count: w.inside.length });
          s.body.append(sentences(document, w.inside, "mono"));
          body.append(s.box);
        }
      });
      els.reads.appendChild(c.box);
      if (i === 0) c.toggle();
    }
  }

  // Plans (commit 16c): sections with counts; cards with a title, a summary and pills; the rest on ▾ ---------
  const PLAN_SECTIONS = [["pending", "Pending", true], ["approved", "Approved", false],
    ["rejected", "Rejected (not revised)", false], ["closed", "Closed", false]];
  const openPlans = new Set(); // plan ids whose cards are open: kept across reloads
  const openSections = new Set(["pending"]);
  let planResult = null; // where the last Approve or Reject shows its result

  async function loadPlans() {
    const all = await api("/api/plans");
    pendingIds = all.pending.map((p) => p.id);
    badge();
    els.plansList.replaceChildren();
    for (const [key, title] of PLAN_SECTIONS) {
      const s = section(document, { title, count: all[key].length, open: openSections.has(key), key });
      s.head.addEventListener("click", () => {
        if (s.body.hidden) openSections.delete(key);
        else openSections.add(key);
      });
      for (const p of all[key]) {
        const id = p.id || p.rel_path;
        const c = card(document, { ...p.card, ref: { kind: "plan", id },
          cls: p.status === "pending" && !plansSeen.has(p.id) ? "fresh" : "" }, (body) => fillPlan(body, id));
        c.box.querySelector?.(".chev")?.addEventListener("click", () => {
          if (openPlans.has(id)) openPlans.delete(id);
          else openPlans.add(id);
        });
        s.body.appendChild(c.box);
        if (openPlans.has(id)) c.toggle();
      }
      els.plansList.appendChild(s.box);
    }
  }

  async function fillPlan(body, id) {
    const d = await api(`/api/plan?id=${encodeURIComponent(id)}`);
    const block = (title, count, open, fill) => {
      const s = section(document, { title, count, open });
      fill(s.body);
      body.appendChild(s.box);
    };
    if (d.reason) body.appendChild(el("div", "why", d.reason_text));
    const spec = el("div", "spec", d.spec_text);
    spec.append(" ", noteLink(d.spec));
    if (d.supersedes) spec.append(` · ${d.supersedes_text} `, noteLink(d.supersedes));
    body.appendChild(spec);
    block("Decisions", d.decision_sentences.length, true, (b) => {
      for (const x of d.decision_sentences) b.appendChild(el("div", `decision${x.new ? " new" : ""}`, x.text));
    });
    block("Tasks", d.task_sentences.length, true, (b) => {
      for (const t of d.task_sentences) {
        const c = card(document, { title: t.text, summary: "", pills: [t.id], ref: { kind: "task", id: `${id}/${t.id}` } },
          (tb) => tb.append(sentences(document, t.facts)));
        b.appendChild(c.box);
      }
    });
    block("What Claude read", d.reads_text.outside.length + d.reads_text.refused.length, false, (b) => {
      b.appendChild(el("div", "", d.reads_text.heading));
      if (d.reads_text.refused.length) b.append(sentences(document, d.reads_text.refused, "warn"));
      b.append(sentences(document, d.reads_text.outside));
      if (d.reads_text.inside.length) b.append(el("div", "muted", d.reads_text.inside_text));
    });
    if (d.changes.length) block("Changes from the previous version", d.changes.length, false, (b) => {
      b.append(sentences(document, d.changes));
      if (d.diff) b.append(viewSource(document, d.diff.map((l) => l.text).join("\n"), "View the diff"));
    });
    if (d.body_html) block("Context", "", false, (b) => {
      const md = el("div", "md");
      md.innerHTML = d.body_html; // server-rendered: HTML off, links http/https/mailto, wikilinks for the drawer
      b.appendChild(md);
    });
    body.appendChild(viewSource(document, d.source));
    if (d.status === "pending" && d.id) {
      const box = el("div", "approval");
      const label = el("label", "tick");
      const tick = document.createElement("input");
      tick.type = "checkbox";
      label.append(tick, ` ${d.question_text}`);
      const approve = el("button", "", "Approve");
      approve.type = "button";
      approve.dataset.action = "";
      const sync = () => { approve.disabled = !tick.checked || !canAct(); };
      tick.addEventListener("change", sync);
      sync();
      const result = el("div", "action-result");
      approve.addEventListener("click", () => {
        if (!tick.checked) return;
        planResult = result;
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
        if (!reason.value.trim()) return;
        planResult = result;
        sendAction("reject", { plan: d.id, reason: reason.value.trim() });
      });
      const row = el("div", "reject-row");
      row.append(reason, reject);
      box.append(label, approve, row, result);
      body.appendChild(box);
    }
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
      // Commit 16d: the open note is a reference container; DeepSeek fetches it with read_note.
      Object.assign(els.drawerBody.dataset, { refKind: "note", refId: n.ref, refTitle: n.ref });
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
        openPlans.clear();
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
        resultInto(planResult, m);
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
      if (tab === "plans") loadPlans().catch(() => {});
      if (tab === "reads") loadReads().catch(() => {});
      els.setUse.disabled = els.setSave.disabled = !canAct();
      els.pickerAsk.disabled = !canAct() || pickerBusy;
      loadPicks().catch(() => {});
    },
    openNote,
    showTab,
  };
}
