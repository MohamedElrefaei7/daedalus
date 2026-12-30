// The Plans page (commit 20a): every plan as a sheet with its status, and one plan on its own page. It shows what the
// server sends, and builds no sentence. ★ Everything here is text (textContent). A link only opens a view, and "Waiting
// for you" is the very component the orchestrator's window uses.
import { carefulButton, steady } from "./careful.js";
import { compare } from "./compare.js";
import { arrange, button, el } from "./dom.js";
import { createIdea } from "./idea.js";
import { mark } from "./ask.js";
import { planPath } from "./route.js";
import { createTalk } from "./talk.js";

// The cards whose title or summary has every word he typed. Pure.
export function matching(cards, typed) {
  const words = typed.toLowerCase().split(/\s+/).filter(Boolean);
  return cards.filter((c) => words.every((w) => `${c.title}\n${c.summary}`.toLowerCase().includes(w)));
}

// ★ With the pointer over the grid, nothing in it moves, comes or goes: a card changes where it is. Pure: which cards to
// show, in which order.
export const settled = (shown, next, over) => (over && shown.length ? shown : next);

export function createPlans({ doc, box, api, act, stop, go, openNote, openPlan, openWindow, waiting, checkup, later = (fn) => setTimeout(fn, 0) }) {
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
  const talk = createTalk({ doc, act, go });
  const idea = createIdea({ doc, act, api, openNote, later }); // ★ the first card (commit 26c)
  list.append(heading, idea.box, talk.box, search, none, grid, finished, left);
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

  // Who adds what, in order (commit 23d). ★ The groups, the order and how far each part is are the server's, from the tasks.
  const addLine = (cls, r) => {
    const line = el(doc, cls === "adds" ? "div" : "span", "adds-row");
    line.append(el(doc, "b", "who", r.who), el(doc, "span", "what", r.what), ...(r.state ? [el(doc, "span", `state ${r.tone}`, r.state)] : []));
    return line;
  };

  function sheet(c) {
    const page = el(doc, "span", "page");
    page.append(el(doc, "strong", "", c.title), el(doc, "span", "one", c.summary), ...c.groups.flatMap((g) => g.rows.map((r) => addLine("", r))));
    return [page, el(doc, "b", "", c.title), el(doc, "span", c.tone, c.label), ...(c.now ? [el(doc, "small", "dim", c.now)] : [])];
  }

  function showList() {
    const { words } = got;
    const cards = matching(got.cards, search.value);
    const byRef = new Map(got.cards.map((c) => [c.ref, c]));
    for (const c of got.cards) {
      const sig = JSON.stringify(c);
      const v = sheets.get(c.ref);
      if (!v) sheets.set(c.ref, { sig, node: mark(a("doc", c.ref, ...sheet(c)), "plan", c.ref, c.title) });
      else if (v.sig !== sig) {
        v.sig = sig;
        v.node.replaceChildren(...sheet(c));
      }
    }
    heading.textContent = words.heading;
    if (got.idea) idea.set(got.idea);
    talk.set(got.talk, got.talk_words);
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
      allow();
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

  const reads = (r) => [...(r.none ? [el(doc, "p", "", r.none)] : []), ...r.parts.flatMap((x) => [el(doc, "p", "", x.heading), ...(x.lines.length ? [lines(x.lines)] : [])]),
    el(doc, "p", "dim", r.missing)];

  // What he can do about this plan. ★ Every button is an action the server checks again and runs as a command.
  let can = { live: false, actions: false };
  const controls = { page: [], bar: [] }; // each part's own, as [element, () => whether it may be used now]
  let part = "page"; // whose are being made
  let working = null; // the action he's waiting for, on this plan
  const said = el(doc, "p", "acted"); // how the last one went
  const allow = () => { for (const [node, ok, always] of [...controls.page, ...controls.bar]) node.disabled = (working !== null && !always) || !ok(); };
  const press = (label, cls, ok, name, args) => {
    const b = carefulButton(doc, label, cls, () => {
      if (b.disabled) return;
      working = name;
      said.className = "acted dim";
      said.textContent = shown.actions.words.working;
      allow();
      act(name, args());
    });
    controls[part].push([b, ok]);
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
    controls[part].push([i, () => can.live]);
    return i;
  };
  const row = (...kids) => {
    const r = el(doc, "div", "act-row");
    r.append(...kids);
    return r;
  };

  // The bar that stays in view: approving with what he picked, or asking for changes (commit 23d).
  const picks = new Map(); // question -> the option he picked, from 1
  let asking = false; // the field for what should be different is open
  const pickOf = (c) => picks.get(c.question) ?? 0; // ★ nothing is picked for him (commit 26c)

  function bar(d) {
    const { approve, change } = d.actions;
    const w = d.plain_words;
    const all = d.plain.choices;
    controls.bar = [];
    if (!approve && !change) return [said];
    part = "bar";
    const out = [];
    if (asking) {
      const f = field(w.change_hint);
      out.push(f, press(w.send, "btn go", () => can.live && !!f.value.trim(), "change", () => ({ plan: change.plan, text: f.value })),
        button(doc, w.never_mind, "btn", () => { asking = false; again(); }));
      later(() => f.focus());
    } else {
      const missing = all.filter((c) => !pickOf(c)), picked = !missing.length;
      const back = all.some((c) => c.options.some((o) => o.back && o.n === pickOf(c))); // ★ then nothing starts: it goes to Claude
      if (approve) out.push(press(back ? w.back : w.start, "btn go", () => can.actions && picked, "approve", () => ({ plan: approve.id, picks: all.map(pickOf) })));
      if (change) {
        const ask = button(doc, w.change, "btn", () => { asking = true; again(); });
        controls.bar.push([ask, () => can.live]);
        out.push(ask);
      }
      out.push(el(doc, "span", "dim", approve && !picked ? w.pick.replace("{left}", () => missing.map((c) => c.question).join(" ")) : d.plain.cost));
    }
    part = "page";
    return [said, row(...out)];
  }

  function choices(d) {
    const w = d.plain_words;
    const all = d.plain.choices;
    if (!all.length) return [];
    return [el(doc, "h2", "", all.length === 1 ? w.one_choice : w.choices.replace("{n}", all.length)), ...all.map((c, n) => {
      const set = el(doc, "fieldset");
      set.append(el(doc, "legend", "", c.question), ...compare(doc, c, w, (o) => { // ★ the suggested one is advice, and isn't picked
        const label = el(doc, "label", "cmp-pick"), r = el(doc, "input");
        Object.assign(r, { type: "radio", name: `choice-${n}`, checked: pickOf(c) === o.n });
        r.setAttribute("aria-label", `${w.choose}: ${o.name}`);
        r.addEventListener("change", () => { picks.set(c.question, o.n); again(); });
        label.append(r, w.choose);
        return label;
      }, openNote));
      return set;
    })];
  }

  const adds = (d) => [el(doc, "h2", "", d.plain.adds), ...d.plain.groups.flatMap((g) => [...(g.name ? [el(doc, "h3", "", g.name)] : []),
    ...g.rows.map((r) => addLine("adds", r))])];

  function follows(d) {
    const w = d.plain_words;
    const { follows: his, leaves, not, brings = [] } = d.plain;
    return [...(brings.length ? [el(doc, "h2", "", w.brings), lines(brings.map((b) => b.text))] : []), ...(his.length ? [el(doc, "h2", "", w.follows), lines(his.map((x) => {
      const li = el(doc, "li", "", x.text);
      if (x.ref) li.append(" ", button(doc, w.open, "linkish", () => openNote(x.ref)));
      return li;
    }))] : []), ...(leaves || not.length ? [el(doc, "h2", "", w.leaves), ...(leaves ? [el(doc, "p", "", leaves)] : []),
      ...(not.length ? [el(doc, "p", "dim", w.not), lines(not)] : [])] : [])];
  }

  function actions(d) {
    const { words, setup, run, merge, update, discard, planning, stop: stops, note } = d.actions;
    const out = [];
    controls.page = [];
    if (stops !== undefined && ["run", "resume"].includes(working)) { // it began: the page now follows it
      working = null;
      said.textContent = "";
    }
    if (planning) out.push(row(...planning.map((x) => press(x.label, "btn", () => can.live, x.name, () => x.args)))); // his request about this plan
    if (setup) { // what it needs from the project, before he approves or runs it
      checkup.show(setup);
      const bad = setup.stuck || setup.rows.some((r) => r.better);
      out.push(fold(`setup ${bad}`, "part", [setup.heading], () => [checkup.box], bad));
    }
    if (stops) {
      const b = button(doc, words.stop, "btn", () => stop());
      controls.page.push([b, () => can.live, true]); // ★ Stop works whatever else is on its way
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
        return [el(doc, "p", "", discard.note), row(...(typed ? [typed] : []), b)];
      }));
    }
    return out;
  }

  // [section, what it shows, how]. ★ Nothing here is worked out on the page.
  const SECTIONS = [
    ["top", (d) => [d.plain.title, d.label, d.tone, d.plain.one, d.plain.now, d.plain.made, d.newer, d.words], (d) => [
      button(doc, d.words.back, "btn", () => go("/plans")), el(doc, "p", `status ${d.tone}`, d.label), el(doc, "h1", "", d.plain.title), el(doc, "p", "one", d.plain.one),
      ...(d.plain.now ? [el(doc, "p", "", d.plain.now)] : []), ...(d.plain.made ? [el(doc, "p", "dim small", d.plain.made)] : []),
      ...(d.newer ? [a("linkish", d.newer.ref, d.newer.text)] : [])]],
    ["unsettled", (d) => d.unsettled, (d) => (d.unsettled ? [el(doc, "h2", "warn", d.unsettled.heading), el(doc, "p", "dim", d.unsettled.who), lines(d.unsettled.lines)] : [])],
    ["adds", (d) => [d.plain.adds, d.plain.groups], adds],
    ["choose", (d) => d.plain.choices, choices],
    ["waiting"],
    ["follows", (d) => [d.plain.follows, d.plain.leaves, d.plain.not, d.plain.brings], follows],
    ["actions", (d) => d.actions, actions],
    ["ideas", (d) => d.plain.ideas, (d) => (d.plain.ideas ? [fold("ideas", "part", [d.plain.ideas.title], () => [lines(d.plain.ideas.lines)])] : [])],
    ["bar", (d) => [d.actions.approve, d.actions.change, d.plain.choices, asking || [d.plain.cost, ...picks]], bar],
  ];
  // What's under "More detail": the tasks, the files, the tests, the tries, and what Claude was given.
  const MORE = [
    ["from", (d) => [d.plain.from, d.plain.unseen], (d) => [...(d.plain.from?.length ? [el(doc, "h2", "", d.plain_words.from), ...d.plain.from.flatMap((f) => {
      const all = lines(f.lines.map((s) => {
        const li = el(doc, "li", "", s.name);
        if (s.quote) li.append(": ", el(doc, "q", "", s.quote));
        if (s.ref) li.append(" ", button(doc, d.plain_words.open, "linkish", () => openNote(s.ref)));
        if (s.gone) li.append(" ", el(doc, "span", "warn", s.gone));
        return li;
      }));
      return [el(doc, "p", "", f.text), ...(f.none ? [el(doc, "p", "warn", f.none)] : []), all];
    })] : []), ...(d.plain.unseen?.length ? [el(doc, "h2", "", d.plain_words.unseen), lines(d.plain.unseen)] : [])]],
    ["brings", (d) => d.plain.brings, (d) => (d.plain.brings?.length ? [el(doc, "h2", "", d.plain_words.brings), lines(d.plain.brings.map((b) => `${b.text}: ${b.name}`))] : [])],
    ["asked_for", (d) => [d.asked_for, d.by], (d) => [...(d.asked_for ? [el(doc, "h2", "", d.asked_for.heading), ...d.asked_for.words.map((w) => el(doc, "div", "code his", w))] : []),
      ...(d.by ? [el(doc, "p", "dim", d.by)] : [])]],
    ["checked", (d) => d.checked, (d) => (d.checked ? [el(doc, "h2", "", d.checked.heading), lines(d.checked.lines)] : [])],
    ["what", (d) => [d.why, d.problem, d.output, d.summary, d.spec], (d) => {
      const more = el(doc, "p", "plan-links");
      more.append(button(doc, d.words.whole, "linkish", () => openPlan(d.ref)));
      if (d.spec) more.append(button(doc, d.words.spec, "linkish", () => openNote(d.spec)));
      return [...(d.why ? [el(doc, "p", "dim", d.why)] : []), ...(d.problem ? [el(doc, "p", "", d.problem)] : []),
        ...(d.output ? [fold("output", "", [d.words.output], () => [el(doc, "div", "code mono", d.output)])] : []), more];
    }],
    ["stands", (d) => d.stands, (d) => [el(doc, "h2", "", d.words.stands), el(doc, "p", "said", d.stands.text),
      el(doc, "p", d.stands.stale ? "warn" : "dim", d.stands.note)]],
    ["tasks", (d) => d.tasks, (d) => [el(doc, "h2", "", d.words.tasks), ...d.tasks.map((t) => task(t, d))]],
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
    ["drop", (d) => d.actions.drop, (d) => (d.actions.drop ? [fold("drop", "part", [d.actions.words.drop], () => { // not this plan at all: nobody changes it
      const { words, drop } = d.actions;
      const why = field(words.why_not);
      return [row(why, press(words.reject, "btn", () => can.actions && !!why.value.trim(), "reject", () => ({ plan: drop.id, reason: why.value.trim() })))];
    })] : [])],
    ["source", (d) => d.source, (d) => [fold("source", "part", [d.words.source], () => [el(doc, "div", "code mono", d.source)])]],
  ];
  const more = el(doc, "details", "more");
  const moreTitle = el(doc, "summary");
  const moreBody = el(doc, "div");
  more.append(moreTitle, moreBody);
  const again = () => shown && showPlan(shown);
  const waitingTitle = el(doc, "h2");
  const answeredTitle = el(doc, "h2");
  const own = { waiting: el(doc, "section", "waits"), answered: el(doc, "section") };
  own.waiting.append(waitingTitle, mine.box);
  own.answered.append(answeredTitle, mine.answered);

  // Once the page itself says why it went wrong, saying it twice helps nobody.
  const settle = (d) => { if (d && d.problem && said.textContent.includes(d.problem)) said.textContent = ""; };

  function showPlan(d) {
    if (!shown || shown.ref !== d.ref) {
      parts.clear();
      opened.clear();
      picks.clear();
      controls.page = [];
      controls.bar = [];
      asking = false;
      more.open = false;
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
    const put = (list) => list.map(([key, what, make]) => {
      if (!what) return own[key];
      const sig = JSON.stringify(what(d)) ?? "";
      if (parts.get(key)?.sig !== sig) { // ★ only what changed is built again, so what he's reading stays
        const node = parts.get(key)?.node || el(doc, "section", key);
        node.replaceChildren(...make(d));
        node.hidden = !node.firstChild;
        parts.set(key, { sig, node });
      }
      return parts.get(key).node;
    });
    arrange(moreBody, put(MORE));
    moreTitle.textContent = d.plain_words.more;
    const nodes = put(SECTIONS);
    nodes.splice(-2, 0, more); // then what he didn't ask for; and the bar is last, so it can stay in view
    allow();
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
      if (idea.done(name, ok, text) || talk.done(name, ok, text)) return true;
      if (working !== name) return false;
      working = null;
      said.className = `acted ${ok ? "" : "warn"}`;
      said.textContent = text;
      settle(shown);
      if (ok && name === "change") {
        asking = false;
        again();
      }
      allow();
      return true;
    },
    setEnabled(c) {
      can = c;
      talk.setEnabled(c);
      idea.setEnabled(c);
      if (!c.live) working = null; // its answer went to another tab
      allow();
    },
  };
}
