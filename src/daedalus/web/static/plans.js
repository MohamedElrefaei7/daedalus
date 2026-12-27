// The Plans page (commit 20a): every plan as a sheet with its status, and one plan on its own page. It shows what the
// server sends, and builds no sentence. ★ Everything here is text (textContent). A link only opens a view, and "Waiting
// for you" is the very component the orchestrator's window uses.
import { carefulButton, steady } from "./careful.js";
import { arrange, button, el } from "./dom.js";
import { mark } from "./ask.js";
import { planPath } from "./route.js";

// The cards whose title or summary has every word he typed. Pure.
export function matching(cards, typed) {
  const words = typed.toLowerCase().split(/\s+/).filter(Boolean);
  return cards.filter((c) => words.every((w) => `${c.title}\n${c.summary}`.toLowerCase().includes(w)));
}

// ★ With the pointer over the grid, nothing in it moves, comes or goes: a card changes where it is. Pure: which cards to
// show, in which order.
export const settled = (shown, next, over) => (over && shown.length ? shown : next);

export function createPlans({ doc, box, api, act, stop, go, openNote, openPlan, openWindow, waiting, checkup }) {
  let at = { view: "work" };
  let asked = 0; // only the newest answer is shown
  const a = (cls, ref, ...kids) => {
    const link = el(doc, "a", cls);
    link.href = planPath(ref);
    link.append(...kids);
    link.addEventListener("click", (e) => {
      if (e.metaKey || e.ctrlKey || e.shiftKey) return; // a new tab, if he wants one
      e.preventDefault();
      go(planPath(ref));
    });
    return link;
  };

  // The page of plans --------------------------------------------------------------------------------------------
  const list = el(doc, "div", "plan-list");
  const heading = el(doc, "h1");
  const search = el(doc, "input", "search");
  const none = el(doc, "p", "none");
  const grid = el(doc, "div", "docs");
  const finished = el(doc, "details", "finished");
  const finishedTitle = el(doc, "summary");
  const old = el(doc, "div", "docs");
  const sheets = new Map(); // ref -> {node, sig}
  let got = null;
  let over = false;
  let order = [];
  search.type = "search";
  finished.append(finishedTitle, old);
  const left = el(doc, "div", "leftovers dim"); // copies that belong to no open plan
  list.append(heading, search, none, grid, finished, left);
  search.addEventListener("input", () => {
    over = false; // he asked for it to change
    showList();
  });
  for (const g of [grid, old]) {
    g.addEventListener("pointerenter", () => { over = true; });
    g.addEventListener("pointerleave", () => {
      over = false;
      if (got) showList();
    });
  }

  function sheet(c, words) {
    const page = el(doc, "span", "page");
    page.append(el(doc, "strong", "", c.title), el(doc, "span", "", c.summary), el(doc, "em", "", words.stands), el(doc, "span", "", c.stands));
    if (c.stands_note) page.append(el(doc, "span", "dim", c.stands_note));
    page.append(el(doc, "em", "", words.tasks), ...c.tasks.map((t) => el(doc, "span", "", t)));
    return [page, el(doc, "b", "", c.title), el(doc, "span", c.tone, c.label), el(doc, "small", "dim", c.why)];
  }

  function showList() {
    const { words } = got;
    const cards = matching(got.cards, search.value);
    const byRef = new Map(got.cards.map((c) => [c.ref, c]));
    for (const c of got.cards) {
      const sig = JSON.stringify(c);
      const v = sheets.get(c.ref);
      if (!v) sheets.set(c.ref, { sig, node: mark(a("doc", c.ref, ...sheet(c, words)), "plan", c.ref, c.title) });
      else if (v.sig !== sig) {
        v.sig = sig;
        v.node.replaceChildren(...sheet(c, words));
      }
    }
    heading.textContent = words.heading;
    search.placeholder = words.search;
    search.setAttribute("aria-label", words.search);
    search.hidden = !got.cards.length;
    finishedTitle.textContent = words.finished;
    order = settled(order, cards.map((c) => c.ref), over);
    const where = (ref) => (over ? sheets.get(ref).node.parentNode === old : byRef.get(ref).finished);
    const live = order.filter((ref) => sheets.has(ref));
    arrange(grid, live.filter((r) => !where(r)).map((r) => sheets.get(r).node));
    arrange(old, live.filter(where).map((r) => sheets.get(r).node));
    if (!over) for (const ref of [...sheets.keys()]) if (!byRef.has(ref)) sheets.delete(ref);
    finished.hidden = !old.firstChild;
    if (search.value && !finished.hidden) finished.open = true;
    none.textContent = got.cards.length ? words.none_found : words.empty;
    none.hidden = cards.length > 0;
    left.replaceChildren(...(got.leftovers || []).map((t) => el(doc, "p", "", t)));
  }

  // One plan ------------------------------------------------------------------------------------------------------
  const page = el(doc, "article", "plan");
  const parts = new Map(); // section -> {node, sig}
  const opened = new Map(); // what he opened or closed on this page
  const mine = waiting(); // {box, set, setEnabled, openFirst}: the Decisions panel's component
  let shown = null;

  // A fold that remembers whether he opened it. Its body is built when it's first opened.
  function fold(key, cls, title, fill, start = false) {
    const d = el(doc, "details", cls);
    const s = el(doc, "summary");
    let filled = false;
    const build = () => {
      if (filled) return;
      filled = true;
      d.append(...fill(d));
    };
    s.append(...title);
    d.append(s);
    d.open = opened.has(key) ? opened.get(key) : start;
    if (d.open) build();
    d.addEventListener("toggle", () => {
      opened.set(key, d.open);
      if (d.open) build();
    });
    return d;
  }

  const lines = (rows, cls = "lines") => {
    const ul = el(doc, "ul", cls);
    ul.append(...rows.map((r) => (typeof r === "string" ? el(doc, "li", "", r) : r)));
    return ul;
  };
  const noteLink = (words, ref) => button(doc, words.open_note, "linkish", () => openNote(ref));

  function task(t, d) {
    const head = [el(doc, "b", "", t.title), el(doc, "span", t.tone, t.state), el(doc, "small", "dim", t.facts)];
    return mark(fold(`task ${t.id}`, "task", head, () => [
      ...(t.note ? [el(doc, "p", "", t.note)] : []),
      ...(t.tries.length ? t.tries.map((x) => {
        const li = lines(x.guards.map((g) => {
          const row = el(doc, "li", g.held ? "ok" : "warn", `${g.mark} ${g.text}`);
          if (!g.held && g.detail) row.append(el(doc, "small", "dim", g.detail));
          return row;
        }), "checks");
        const one = mark(el(doc, "div", "try"), "iteration", `${d.ref}/${t.id}`, x.text);
        one.append(el(doc, "p", "", x.text), li);
        if (x.log) one.append(button(doc, d.words.log, "linkish", () => openNote(x.log)), " ");
        if (x.window) one.append(button(doc, x.window.text, "linkish", () => openWindow(x.window.agent, x.window.part)));
        return one;
      }) : [el(doc, "p", "dim", d.words.no_tries)]),
      fold(`asked ${t.id}`, "", [d.words.asked], () => [lines(t.plan)]),
    ]), "task", `${d.ref}/${t.id}`, t.title);
  }

  function file(f, d) {
    return fold(`file ${f.path}`, "file", [el(doc, "span", "mono", f.text)], (node) => {
      const code = el(doc, "div", "code mono");
      api(`/api/plan_file?plan=${encodeURIComponent(d.ref)}&path=${encodeURIComponent(f.path)}`).then((x) => {
        code.replaceChildren(...x.lines.map((l) => el(doc, "div", l.kind, l.text)));
        if (x.cut) node.append(el(doc, "p", "dim", x.cut));
      }).catch((e) => { code.textContent = String(e.message || e); });
      return [code];
    });
  }

  const reads = (r) => [el(doc, "p", "", r.heading), ...(r.refused.length ? [lines(r.refused)] : []),
    ...(r.outside.length ? [lines(r.outside)] : []), ...(r.inside_text ? [el(doc, "p", "", r.inside_text), lines(r.inside)] : [])];

  // What he can do about this plan. ★ Every button is an action the server checks again and runs as a command.
  let can = { live: false, actions: false };
  let controls = []; // [element, () => whether it may be used now]
  let working = null; // the action he's waiting for, on this plan
  const said = el(doc, "p", "acted"); // how the last one went
  const allow = () => { for (const [node, ok, always] of controls) node.disabled = (working !== null && !always) || !ok(); };
  const press = (label, cls, ok, name, args) => {
    const b = carefulButton(doc, label, cls, () => {
      if (b.disabled) return;
      working = name;
      said.className = "acted dim";
      said.textContent = shown.actions.words.working;
      allow();
      act(name, args());
    });
    controls.push([b, ok]);
    return b;
  };
  const typedText = new Map(); // what he has typed, kept when something else on the page changes
  const field = (hint) => {
    const i = el(doc, "input", "field");
    i.type = "text";
    i.value = typedText.get(hint) || "";
    i.addEventListener("input", () => { typedText.set(hint, i.value); allow(); });
    i.placeholder = hint;
    i.setAttribute("aria-label", hint);
    controls.push([i, () => can.live]);
    return i;
  };
  const row = (...kids) => {
    const r = el(doc, "div", "act-row");
    r.append(...kids);
    return r;
  };

  function actions(d) {
    const { words, setup, approve, run, merge, update, discard, stop: stops, note } = d.actions;
    const out = [];
    controls = [];
    if (stops !== undefined && ["run", "resume"].includes(working)) { // it began: the page now follows it
      working = null;
      said.textContent = "";
    }
    if (setup) { // what it needs from the project, before he approves or runs it
      checkup.show(setup);
      const bad = setup.stuck || setup.rows.some((r) => r.better);
      out.push(fold(`setup ${bad}`, "part", [setup.heading], () => [checkup.box], bad));
    }
    if (approve) {
      const label = el(doc, "label", "tick");
      const tick = el(doc, "input");
      tick.type = "checkbox";
      label.append(tick, ` ${approve.tick}`);
      controls.push([tick, () => can.live]);
      const why = field(words.why_not);
      out.push(row(label, press(words.approve, "btn go", () => can.actions && tick.checked, "approve",
        () => ({ plan: approve.id, accept: tick.checked, new_decisions: approve.new }))),
      row(why, press(words.reject, "btn", () => can.live && !!why.value.trim(), "reject", () => ({ plan: approve.id, reason: why.value.trim() }))));
      tick.addEventListener("input", allow);
    }
    if (stops) {
      const b = button(doc, words.stop, "btn", () => stop());
      controls.push([b, () => can.live, true]); // ★ Stop works whatever else is on its way
      out.push(row(b));
    }
    if (run) {
      out.push(row(press(run.label, "btn go", () => can.actions && !run.blocked, run.name, () => run.args), el(doc, "span", run.blocked ? "warn" : "dim", run.blocked || run.note)));
    }
    if (merge) out.push(row(press(merge.label, "btn go", () => can.actions, "wt_merge", () => ({ slug: merge.slug })), el(doc, "span", "dim", merge.note)));
    if (update) out.push(row(press(update.label, "btn go", () => can.actions, "update", () => ({ plan: update.plan })), el(doc, "span", "dim", update.note)));
    if (note) out.push(el(doc, "p", "dim", note));
    if (discard) {
      out.push(fold("discard", "discard", [words.discard], () => {
        const typed = discard.type ? field(discard.type) : null;
        const b = press(words.discard, "btn", () => can.actions && (!typed || typed.value.trim() === discard.type), "discard",
          () => ({ plan: discard.plan, ...(typed ? { typed: typed.value.trim() } : {}) }));
        allow();
        return [el(doc, "p", "", discard.note), row(...(typed ? [typed] : []), b)];
      }));
    }
    out.push(said);
    allow();
    return out;
  }

  // [section, what it shows, how]. ★ Nothing here is worked out on the page.
  const SECTIONS = [
    ["top", (d) => [d.title, d.label, d.tone, d.why, d.problem, d.output, d.summary, d.newer, d.words], (d) => {
      const back = button(doc, d.words.back, "btn", () => go("/plans"));
      const more = el(doc, "p", "plan-links");
      more.append(button(doc, d.words.whole, "linkish", () => openPlan(d.ref)));
      if (d.spec) more.append(button(doc, d.words.spec, "linkish", () => openNote(d.spec)));
      return [back, el(doc, "h1", "", d.title), el(doc, "p", `status ${d.tone}`, d.label), ...(d.why ? [el(doc, "p", "dim", d.why)] : []),
        ...(d.problem ? [el(doc, "p", "", d.problem)] : []),
        ...(d.output ? [fold("output", "", [d.words.output], () => [el(doc, "div", "code mono", d.output)])] : []),
        ...(d.newer ? [a("linkish", d.newer.ref, d.newer.text)] : []), el(doc, "p", "", d.summary), more];
    }],
    ["actions", (d) => d.actions, actions],
    ["stands", (d) => d.stands, (d) => [el(doc, "h2", "", d.words.stands), el(doc, "p", "said", d.stands.text),
      el(doc, "p", d.stands.stale ? "warn" : "dim", d.stands.note)]],
    ["tasks", (d) => d.tasks, (d) => [el(doc, "h2", "", d.words.tasks), ...d.tasks.map((t) => task(t, d))]],
    ["waiting"],
    ["decisions", (d) => d.decisions, (d) => [el(doc, "h2", "", d.words.decisions), ...(d.decisions.length ? [lines(d.decisions.map((x) => {
      const li = el(doc, "li");
      li.append(x.text);
      if (x.ref) li.append(" ", noteLink(d.words, x.ref));
      if (x.verdict) li.append(el(doc, "div", "dim", x.verdict));
      return li;
    }))] : [el(doc, "p", "dim", d.words.no_decisions)])]],
    ["answered"],
    ["saved", (d) => d.saved, (d) => (d.saved.length ? [el(doc, "h2", "", d.words.saved), ...d.saved.flatMap((s) =>
      [el(doc, "h4", "", s.question), el(doc, "p", s.suggested ? "said" : "dim", s.answer)])] : [])],
    ["notes", (d) => d.notes, (d) => (d.notes.length ? [el(doc, "h2", "", d.words.notes), lines(d.notes.map((n) => {
      const li = el(doc, "li", "", n.text);
      li.append(" ", noteLink(d.words, n.ref));
      return li;
    }))] : [])],
    ["files", (d) => [d.files, d.files_note], (d) => [el(doc, "h2", "", d.words.files), ...d.files.map((f) => file(f, d)),
      ...(d.files_note ? [el(doc, "p", "dim", d.files_note)] : [])]],
    ["reads", (d) => d.reads, (d) => [fold("reads", "part", [d.words.reads], () => reads(d.reads))]],
    ["versions", (d) => d.versions, (d) => (d.versions.length ? [el(doc, "h2", "", d.words.versions), ...d.versions.flatMap((v) =>
      [v.here ? el(doc, "p", "", v.text) : a("linkish", v.ref, v.text), ...(v.changes.length ? [lines(v.changes)] : []),
      ...(v.diff.length ? [fold(`diff ${v.ref}`, "part", [d.words.diff], () => {
        const code = el(doc, "div", "code mono");
        code.append(...v.diff.map((l) => el(doc, "div", l.kind, l.text)));
        return [code];
      })] : [])])] : [])],
    ["source", (d) => d.source, (d) => [fold("source", "part", [d.words.source], () => [el(doc, "div", "code mono", d.source)])]],
  ];
  const waitingTitle = el(doc, "h2");
  const answeredTitle = el(doc, "h2");
  const own = { waiting: el(doc, "section"), answered: el(doc, "section") };
  own.waiting.append(waitingTitle, mine.box);
  own.answered.append(answeredTitle, mine.answered);

  // Once the page itself says why it went wrong, saying it twice helps nobody.
  const settle = (d) => { if (d && d.problem && said.textContent.includes(d.problem)) said.textContent = ""; };

  function showPlan(d) {
    if (!shown || shown.ref !== d.ref) {
      parts.clear();
      opened.clear();
      working = null;
      said.textContent = "";
      typedText.clear();
    }
    shown = d;
    mark(page, "plan", d.ref, d.title);
    settle(d);
    waitingTitle.textContent = d.words.waiting;
    answeredTitle.textContent = d.words.answered;
    const stay = steady(page);
    const nodes = SECTIONS.map(([key, what, make]) => {
      if (!what) return own[key];
      const sig = JSON.stringify(what(d));
      if (parts.get(key)?.sig !== sig) { // ★ only what changed is built again, so what he's reading stays
        const node = parts.get(key)?.node || el(doc, "section", key);
        node.replaceChildren(...make(d));
        node.hidden = !node.firstChild;
        parts.set(key, { sig, node });
      }
      return parts.get(key).node;
    });
    arrange(page, nodes, own.waiting);
    own.answered.hidden = !d.without_you.length;
    mine.setAnswered(d.without_you);
    stay();
  }

  function failed(text) {
    shown = null;
    parts.clear();
    const back = button(doc, got ? got.words.heading : "Plans", "btn", () => go("/plans"));
    page.replaceChildren(back, el(doc, "p", "none", text));
  }

  async function refresh() {
    const mineNow = asked += 1;
    const { view, ref } = at;
    if (view === "work") return;
    try {
      const d = await api(view === "plans" ? "/api/plan_cards" : `/api/plan_page?plan=${encodeURIComponent(ref)}`);
      if (mineNow !== asked) return;
      if (view === "plans") {
        got = d;
        showList();
      } else showPlan(d);
      arrange(box, [view === "plans" ? list : page]);
    } catch (e) {
      if (mineNow !== asked) return;
      failed(String(e.message || e));
      arrange(box, [page]);
    }
  }

  return {
    refresh,
    async show(to) {
      const other = to.view !== at.view || to.ref !== at.ref;
      at = to;
      if (!other) return refresh();
      over = false;
      mine.set(to.view === "plan" ? to.ref : null);
      await refresh();
      box.scrollTop = 0;
      return mine.openFirst();
    },
    done(name, ok, text) { // how what he pressed here went
      if (working !== name) return false;
      working = null;
      said.className = `acted ${ok ? "" : "warn"}`;
      said.textContent = text;
      settle(shown);
      allow();
      return true;
    },
    setEnabled(c) {
      can = c;
      if (!c.live) working = null; // its answer went to another tab
      allow();
    },
  };
}
