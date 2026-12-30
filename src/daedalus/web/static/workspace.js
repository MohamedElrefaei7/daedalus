// The workspace (commit 17b): the page Mohamed watches his agents on. It draws what the server sends and decides
// nothing. ★ Everything on it is text (textContent); the drawer's note is the one piece of server-rendered HTML
// (drawer.js). ★ Each control sends what the old page's does, so it goes through the same command layer and checks.
import { CHANNEL } from "./token.js";
import { OLD_PAGE, V, createSession, whyClosed } from "./boot.js";
import { createApi } from "./api.js";
import { buildCard, statusLabel } from "./cards.js";
import { controls } from "./session.js";
import { titleWithBadge } from "./runs.js";
import { createQuestions } from "./questions.js";
import { initDrawer } from "./drawer.js";
import { createCards, createLint } from "./agentcard.js";
import { createFeed } from "./feed.js";
import { createGraph, symbol } from "./graph.js";
import { createGlance, createLog } from "./windows.js";
import { createAsk, createChip, mark, sayMessage } from "./ask.js";
import { grow, stayAtEnd } from "./dom.js";
import { createUploads, postFile } from "./uploads.js";
import { createDecisions, createPlaces } from "./decisions.js";
import { createPlans } from "./plans.js";
import { createVersions } from "./versions.js";
import { planPath, route } from "./route.js";
import { createNewAgent } from "./newagent.js";
import { createNewProject } from "./newproject.js";
import { createPanel } from "./panel.js";
import { createStrip } from "./strip.js";
import { initSplit } from "./split.js";
import { createCheckup } from "./checkup.js";
import { createCount } from "./phrases.js";
import { createRings } from "./rings.js";

const $ = (id) => document.getElementById(id);
const el = (tag, cls, text) => {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
};
// A command's output arrives as the server's HTML; here it's shown as its text. An inert document: nothing in it runs.
const textOf = (html) => new DOMParser().parseFromString(html.replace(/<\/(div|p|tr|li|h\d|caption)>/g, "\n$&"), "text/html").body.textContent.replace(/\n{3,}/g, "\n\n").trim();

const ORCHESTRATOR = "orchestrator";
let ws = null;
let role = null;
let busy = false;
let talk = false; // a plan is running, and the orchestrator can be talked to
let ended = false;
let replaying = false; // between hello and the first status: the server repeats the session's earlier messages
let project = null;
let agents = [];
let streaming = null; // the reply being written, until the transcript has it
const questions = createQuestions(document, (m) => send(m)); // what agents wait on, each by its id
const cards = new Map(); // unanswered action cards, by id
const asked = new Map(); // an action's id -> the item it was for, so what the server says about it goes on that card
let acts = 0;
const fixing = new Map(); // a Fix's action id -> its agent, so what came of it shows by its errors
function act(name, args, item) {
  if (!can().live) return null;
  const id = `w${acts += 1}-${Date.now()}`;
  if (item) asked.set(id, item);
  if (name === "fix") fixing.set(id, args.agent);
  send({ type: "action", id, name, args });
  return id;
}
const confirm = (id, answer) => { if (can().live) send({ type: "confirm_response", id, answer }); };
const places = createPlaces(act);
const decisions = createDecisions({ doc: document, box: $("stack"), empty: "Nothing is waiting for you.", act: places.act, confirm,
  openNote: (ref) => showNote(ref), openPlan: (ref) => go(planPath(ref)), see: (args) => seeIt(args) });
places.add(decisions);
$("ways").append(decisions.switch);
let planRef = ""; // the plan whose page is open
let waits = { items: [], without_you: [] }; // the server's list
const can = () => controls({ role, ended, busy, talk });

function send(obj) {
  if (!ws || ws.readyState !== WebSocket.OPEN) return false;
  ws.send(JSON.stringify({ v: V, project, ...obj })); // ★ the project he sees: the server refuses it if another one is open by then
  return true;
}

const api = createApi({ fetch: (path, how) => window.fetch(path, how), token: () => session.token(), project: () => project });

// The graph -------------------------------------------------------------------------------------------------
const still = window.matchMedia("(prefers-reduced-motion: reduce)");
const feed = createFeed(() => performance.now());
const openNote = initDrawer({ doc: document, win: window, api,
  mark: (ref, seen) => can().live && send({ type: "action", id: "checked", name: "checked", args: { ref, seen } }),
  undo: (id) => can().live && send({ type: "action", id: `undo-${id}`, name: "undo", args: { id } }) });
function showNote(ref, url) { // over the window it was opened from, which is modal
  ([win, $("checkup")].find((d) => d.open) || document.body).append($("drawer"));
  openNote(ref, url);
}
let timer = null;
let drawAt = 0;

function later(ms) { // one timer, for whichever comes first
  const at = performance.now() + ms;
  if (timer && drawAt <= at) return;
  clearTimeout(timer);
  drawAt = at;
  timer = setTimeout(() => {
    timer = null;
    paint();
  }, ms + 5);
}

function paint() {
  feed.settle();
  graph.draw();
  const due = feed.due();
  if (due !== null) later(due);
}

const graph = createGraph({
  doc: document, svg: $("graph"), still, feed, later,
  onAgent: (slug) => openWindow(slug),
  onPress: (id) => { if (graph.index().files.get(id)?.note) showNote(id); }, // a note opens, and nothing else happens
  onUnknown: (target) => {
    if (missed.has(target)) return; // asked once: a secrets-list file never comes, and its folder stands for it
    missed.add(target);
    clearTimeout(refetch);
    refetch = setTimeout(loadGraph, 250);
  },
});
let shownAt = 0;
requestAnimationFrame(function tick(t) { // the browser stops calling this in a hidden tab
  const dt = Math.min(0.1, (t - shownAt) / 1000);
  shownAt = t;
  if (!$("work").hidden) graph.frame(dt);
  requestAnimationFrame(tick);
});
let missed = new Set();
let refetch = null;
let graphText = "";

async function loadGraph() {
  try {
    const g = await api("/api/graph");
    const text = JSON.stringify(g);
    if (g.project !== project || text === graphText) return;
    graphText = text;
    graph.setGraph(g);
    paint();
  } catch { /* the next event or job asks again */ }
}

let early = []; // a switched project's messages can arrive before the hello that names it
function onActivity(m) {
  if (m.project !== project) {
    early.push(m);
    return;
  }
  const got = feed.apply(m);
  graph.skipped(got.skipped);
  paint();
  if (got.all || got.refresh.has(log.agent())) log.refresh().then(replyLanded);
}

new ResizeObserver(() => requestAnimationFrame(() => { graph.redraw(); paint(); })).observe($("stage"));
// What lies over the graph: no name shows half beneath it.
const lids = [$("add-agent"), $("behind"), document.querySelector(".key")];
const fixed = [$("add-agent"), document.querySelector(".key")]; // always there, so no agent sits beneath them
const covering = new ResizeObserver(() => {
  const at = $("graph").getBoundingClientRect();
  const boxes = (list) => list.map((e) => e.getBoundingClientRect()).filter((r) => r.width).map((r) => ({ x: r.x - at.x, y: r.y - at.y, w: r.width, h: r.height }));
  graph.setCovers(boxes(lids), boxes(fixed));
});
for (const e of [...lids, $("stage")]) covering.observe(e);
document.fonts.load("16px Michroma", "CODER").catch(() => {});
symbol(document, $("logo"));

// The top bar and the cards ----------------------------------------------------------------------------------
const rings = createRings({ doc: document, box: $("use"), button: $("tokens"), panel: $("by-agent") });
const count = createCount({ show: (text) => { $("count-seen").textContent = text; }, hear: (text) => { $("count-said").textContent = text; } });

function onMeter({ bar, agents: used }) {
  rings.set(used);
  $("up").textContent = bar.up;
  $("down").textContent = bar.down;
  $("today-bar").value = bar.share;
  $("today").textContent = bar.today;
  $("period").textContent = bar.period;
}

function closeMenu() {
  $("project-menu").hidden = true;
  $("project").setAttribute("aria-expanded", "false");
}

function renderProjects(projects) {
  const items = projects.map((p) => {
    const b = el("button", "", p.name);
    b.type = "button";
    b.append(el("small", "", p.note));
    b.dataset.active = p.active;
    b.addEventListener("click", () => {
      closeMenu();
      if (!p.active && can().live) send({ type: "command", line: `/vault ${p.name}` });
    });
    return b;
  });
  const check = el("button", "", "Check this project");
  check.type = "button";
  check.append(el("small", "", "What a plan will need, and whether it's there"));
  check.addEventListener("click", () => {
    closeMenu();
    openCheckup();
  });
  const begin = el("button", "", "New project");
  begin.type = "button";
  begin.append(el("small", "", "Start one from nothing"));
  begin.addEventListener("click", () => {
    closeMenu();
    newProject.open();
  });
  $("project-menu").replaceChildren(...items, begin, check);
}

$("project").addEventListener("click", (e) => {
  e.stopPropagation();
  const open = $("project-menu").hidden;
  $("project-menu").hidden = !open;
  $("project").setAttribute("aria-expanded", String(open));
});
document.addEventListener("click", closeMenu);
document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeMenu(); });

const agentCards = createCards(document, $("cards"), { open: (slug) => openWindow(slug), point: (slug, on) => graph.call(slug, on) });
const panel = createPanel({ doc: document, win: globalThis, work: $("work"), cards: $("cards"), handle: $("sash"), over: $("strip") });
for (const e of [$("work"), $("strip")]) new ResizeObserver(() => panel.fit()).observe(e);
const strip = createStrip({ doc: document, box: $("strip"), go: ({ to, ref }) => { // ★ by its own name, and nothing else happens
  if (to === "decision") openWindow(ORCHESTRATOR, "", ref);
  else if (to === "plan") go(planPath(ref));
  else if (to === "plans") go("/plans");
  else if (to === "setup") openCheckup();
  else if (to === "version") {
    versions.pick(ref);
    go("/versions");
  }
} });
const connected = () => role !== null && !ended;
const lint = createLint(document, { fix: (slug) => can().actions && act("fix", { agent: slug }),
  check: (slug) => fixing.set(act("check_lint", {}), slug),
  openItem: () => go("/versions") }); // a finished fix waits there
$("lint").append(lint.box);
const showLint = () => lint.update(log.agent(), agents.find((a) => a.slug === log.agent())?.lint); // the window's agent's
let agentsTimer = null;
let lastAgents = null;

function onAgents(m) { // at most a few times a second: an agent between two steps shouldn't flicker
  if (m.project !== project) {
    early.push(m);
    return;
  }
  lastAgents = m;
  if (agentsTimer) return;
  agentsTimer = setTimeout(() => {
    agentsTimer = null;
    if (lastAgents.project === project) showAgents(lastAgents);
  }, agents.length ? 300 : 0);
}

function showAgents(m) {
  agents = m.agents;
  count.set(m.count, m.count_said);
  count.working(busy || talk || agents.some((a) => a.working));
  $("behind").textContent = m.behind;
  $("behind").hidden = !m.behind;
  agentCards.set(agents);
  panel.fit();
  showLint();
  waits = m;
  $("setup").textContent = m.setup;
  $("setup").hidden = !m.setup;
  $("planning").textContent = m.planning;
  $("planning").hidden = !m.planning;
  $("nav-plans").textContent = m.plans_waiting ? `Plans (${m.plans_waiting})` : "Plans";
  $("versions-need").textContent = m.versions ? String(m.versions) : "";
  $("versions-need").hidden = !m.versions;
  $("nav-versions").setAttribute("aria-label", m.versions ? `Versions, ${m.versions} waiting for you` : "Versions");
  showDecisions();
  strip.set(m.strip, decisions.handled());
  plansMoved();
  log.keepingPlace(() => {
    $("brief-text").textContent = m.brief;
    $("brief").hidden = !m.brief || log.agent() !== ORCHESTRATOR;
  });
  showFrom();
  sayNow();
  document.title = titleWithBadge(`daedalus · ${project}`, document.hidden && m.waiting > 0);
  graph.setAgents(agents);
}
document.addEventListener("visibilitychange", () => { if (!document.hidden && project) document.title = `daedalus · ${project}`; });

const newAgent = createNewAgent({ doc: document, dialog: $("new"), api, act, live: () => can().live });
$("new").append(newAgent.form);
$("add-agent").addEventListener("click", () => newAgent.open());
const newProject = createNewProject({ doc: document, dialog: $("new-project"), api, act, live: () => can().live });
$("new-project").append(newProject.form);

// The checkup (commit 22e): from the project's menu, and beside Approve and Run on a plan's page.
const roleNote = (path) => showNote(`${project}:${path}`);
const checkup = createCheckup({ doc: document, act, openNote: roleNote, changed: () => showCheckup() });
const planCheckup = createCheckup({ doc: document, act, openNote: roleNote, changed: () => plansMoved() });
$("checkup-body").append(checkup.box);
async function showCheckup() {
  try {
    const d = await api("/api/checkup");
    $("checkup-title").textContent = d.heading;
    checkup.show(d);
  } catch (e) { $("checkup-title").textContent = String(e.message || e); }
}
async function openCheckup() {
  if (!$("checkup").open) $("checkup").showModal();
  await showCheckup();
  checkup.check(); // what isn't known yet is asked now
}
$("setup").addEventListener("click", openCheckup);
$("checkup-close").addEventListener("click", () => $("checkup").close());
$("checkup").addEventListener("click", (e) => { if (e.target === $("checkup")) $("checkup").close(); });

// The windows ------------------------------------------------------------------------------------------------
const win = $("window");
initSplit({ doc: document, win: window, box: $("split"), grip: $("grip") });

// The Plans page ----------------------------------------------------------------------------------------------
const plans = createPlans({
  doc: document, box: $("plans"), api, go, act, checkup: planCheckup, stop: () => send({ type: "cancel" }),
  openNote: (ref) => showNote(ref),
  openPlan: (ref) => showNote(ref, `/api/plan_text?plan=${encodeURIComponent(ref)}`),
  openWindow: (slug, part) => openWindow(slug, part),
  waiting() {
    const box = el("div", "stack");
    const onPlan = createDecisions({ doc: document, box, empty: "Nothing about this plan is waiting for you.", scroller: null, mover: $("plans"), act: places.act, confirm, openNote: (ref) => showNote(ref),
      see: (args) => seeIt(args), elsewhere: (id) => openWindow(ORCHESTRATOR).then(() => decisions.open(id)) });
    places.add(onPlan, () => planRef);
    return { box, answered: onPlan.answered, setAnswered: onPlan.setAnswered, openFirst: onPlan.openFirst,
      set(ref) {
        planRef = ref || "";
        showDecisions();
      } };
  },
});

// The Versions page (commit 25a) ----------------------------------------------------------------------------------
const versions = createVersions({ doc: document, box: $("versions"), api, act, still, send: (m) => can().live && send(m),
  open: ({ where, ref }) => {
    go(where === "plan" ? planPath(ref) : "/");
    if (where === "decisions") openWindow(ORCHESTRATOR, "", ref);
  } });
new ResizeObserver(() => versions.fit()).observe($("versions"));
function seeIt(args) { // commit 26a: a running copy, where its link and its Close are
  if (can().live && send({ type: "versions_press", do: "try", args })) go("/versions");
}

function go(path) { // ★ to a view, and nothing else
  if (win.open) win.close();
  window.history.pushState(null, "", path);
  showView();
}

function showView() {
  const at = route(window.location.pathname);
  $("work").hidden = at.view !== "work";
  $("plans").hidden = at.view !== "plans" && at.view !== "plan";
  $("versions").hidden = at.view !== "versions";
  for (const [id, on] of [["nav-work", at.view === "work"], ["nav-plans", !$("plans").hidden], ["nav-versions", at.view === "versions"]]) {
    if (on) $(id).setAttribute("aria-current", "page");
    else $(id).removeAttribute("aria-current");
  }
  if (!project) return;
  plans.show(at.view === "versions" ? { view: "work" } : at);
  versions.show(at.view === "versions");
}
window.addEventListener("popstate", showView);
for (const id of ["nav-work", "nav-plans", "nav-versions", "planning"]) { // the last shows while something is planned, and leads to the conversation
  $(id).addEventListener("click", (e) => {
    if (e.metaKey || e.ctrlKey || e.shiftKey) return;
    e.preventDefault();
    go($(id).getAttribute("href"));
  });
}

let plansTimer = null;
function plansMoved() { // something in the records changed: at most a few times a second
  if (plansTimer || !project) return;
  plansTimer = setTimeout(() => {
    plansTimer = null;
    plans.refresh();
  }, 300);
}

function showDecisions() { // everything that waits for him: the session's questions and cards, then the list
  places.set({ asks: questions.list(), first: [
    ...[...cards].map(([id, v]) => ({ id: `c-${id}`, small: v.small, title: v.title, body: v.box }))], items: waits.items, without_you: waits.without_you, kept: waits.kept && { ...waits.kept, added: waits.added?.rows || [] } }, planRef !== "" && !win.open);
  const title = decisions.count() ? `Decisions (${decisions.count()})` : "Decisions";
  $("decisions-title").textContent = title;
  $("tab-decisions").textContent = title;
}

function pickTab(activity) { // on a narrow window the two panels are tabs
  $("split").classList.toggle("activity", activity);
  $("tab-activity").setAttribute("aria-pressed", String(activity));
  $("tab-decisions").setAttribute("aria-pressed", String(!activity));
  if (activity) $("log").scrollTop = $("log").scrollHeight;
}
$("tab-decisions").addEventListener("click", () => pickTab(false));
$("tab-activity").addEventListener("click", () => pickTab(true));
const glance = createGlance({ doc: document, box: $("glance"), now: $("now"), lately: $("lately"), every: $("every"), steps: $("steps"), log: $("log") });
const sayNow = () => glance.say(agents.find((a) => a.slug === log.agent())?.now || "");
const log = createLog({
  doc: document, log: $("log"), onLoaded: (got) => glance.set(got),
  onUndo: (id) => { if (can().live) send({ type: "action", id: `undo-${id}`, name: "undo", args: { id } }); },
  onNote: (ref) => showNote(ref),
  folded: (slug) => slug === ORCHESTRATOR, // the others' steps are what he opened their window for
  fetchEntries: (agent, at, part) => api(`/api/transcript?agent=${encodeURIComponent(agent)}&event=${at.event}&row=${at.row}&part=${encodeURIComponent(part)}`),
});

stayAtEnd($("log"));

let fromText = "";
function showFrom() { // what the window's agent is working from; for Claude, what it has and why
  const from = agents.find((a) => a.slug === log.agent())?.from;
  const text = JSON.stringify([log.agent(), from]);
  if (text === fromText) return;
  fromText = text;
  $("from").hidden = !from || !from.line;
  if (!from) return;
  $("from").querySelector("summary").textContent = from.line;
  $("from").querySelector("ul").replaceChildren(...from.rows.map((r) => {
    const li = el("li", "", r.ref ? "" : r.text);
    if (r.ref) {
      const b = el("button", "link", r.text);
      b.type = "button";
      b.addEventListener("click", () => showNote(r.ref));
      li.append(b);
    }
    return li;
  }));
}

async function openWindow(slug, part = "", item = "") { // `item`: the one that's open in Decisions; the first, if none is named
  const a = agents.find((x) => x.slug === slug);
  if (!a) return;
  mark($("activity"), "agent", slug, `${a.name}'s window`);
  $("window-name").textContent = a.name;
  $("window-about").textContent = a.about;
  const two = slug === ORCHESTRATOR;
  win.classList.toggle("duo", two);
  $("composer").hidden = !two; // ★ every other window is view only; the server refuses too
  $("brief").hidden = !two || !$("brief-text").textContent;
  pickTab(false);
  if (!win.open) win.showModal();
  glance.open(!two, !!part);
  const loading = log.open(slug, part);
  sayNow();
  $("from").open = false;
  showFrom();
  showLint();
  showDecisions();
  setEnabled();
  if (item) decisions.only(item);
  else decisions.openFirst();
  if (two && !decisions.count()) $("input").focus();
  await loading;
}
$("window-close").addEventListener("click", () => win.close());
win.addEventListener("close", () => {
  log.close();
  streaming = null;
  $("drawer").hidden = true;
  showDecisions(); // a question that's open now goes where he is
});
win.addEventListener("click", (e) => { if (e.target === win) win.close(); }); // the backdrop

function aside(text) { // what the session itself says: a command's output, a refusal
  if (!text || replaying) return;
  if (log.agent() === ORCHESTRATOR) log.aside(text);
}

function onToken(m) {
  if (m.kind !== "content" || log.agent() !== ORCHESTRATOR) return;
  if (!streaming) {
    streaming = { box: el("div", "said streaming"), done: false };
    log.setTail(streaming.box);
  }
  log.keepingPlace(() => streaming.box.append(m.text)); // a text node
}
function replyLanded() { // the transcript has the reply now, so the streamed copy goes
  if (streaming && streaming.done) {
    streaming = null;
    log.setTail(null);
  }
}

function setEnabled() {
  const c = can();
  $("input").disabled = !c.input;
  $("send").disabled = !c.send;
  uploads.setEnabled(c.actions);
  $("add-agent").disabled = !c.live;
  $("stop").hidden = !c.stop || log.agent() !== ORCHESTRATOR; // the others are view only
  for (const b of $("project-menu").querySelectorAll("button")) b.disabled = b.dataset.active === "true" || !c.live; // ★ another project opens while this one works
  for (const v of cards.values()) {
    if (!v.refresh) v.show.disabled = !c.actions;
    else {
      v.cancel.disabled = !c.actions;
      v.refresh();
      if (!c.actions) v.doIt.disabled = true;
    }
  }
  questions.setEnabled(c.live);
  agentCards.setKnown(connected());
  lint.setEnabled(c.actions);
  plans.setEnabled(c);
  versions.setEnabled(c.live);
  checkup.setEnabled(c);
  planCheckup.setEnabled(c);
  places.setEnabled(c.live); // an agent may be waiting, so these don't wait for the plan
}

// What waits for Mohamed: action cards, the loop's check-ins, and any other question a command asks.
function onCard(m) {
  const view = buildCard(document, m, (msg) => { if (can().actions) send(msg); });
  cards.set(m.id, Object.assign(view, { small: "To do. The orchestrator suggests it", title: m.heading }));
  showDecisions();
  setEnabled();
}

function onCardDone(m) {
  const view = cards.get(m.id);
  if (!view) return;
  cards.delete(m.id);
  showDecisions();
  aside(`${statusLabel(m.status)}: ${view.title}\n${textOf(m.html)}`);
  setEnabled();
}

function onDrafts(m) {
  const box = el("div", "card");
  const show = el("button", "", `Show ${m.count === 1 ? "it" : `all ${m.count}`}`);
  show.type = "button";
  show.addEventListener("click", (e) => {
    if (!e.isTrusted || !can().actions) return;
    send({ type: "show_drafts", id: m.id });
    cards.delete(m.id);
    showDecisions();
    setEnabled();
  });
  box.append(show);
  cards.set(m.id, { box, show, small: "Drafts", title: m.text });
  showDecisions();
  setEnabled();
}

function onConfirm(m) {
  if (m.item) return; // it's in the list
  questions.add(m);
  showDecisions();
  setEnabled();
}

function closeQuestion(id = null) {
  questions.close(id);
  showDecisions();
  setEnabled();
}

$("composer").addEventListener("submit", (e) => {
  e.preventDefault();
  const typed = $("input").value;
  const text = typed.trim();
  if (!(text || composer.quote) || !can().send) return;
  $("input").value = "";
  grow($("input"));
  if (text.startsWith("/") && !composer.ref) send({ type: "command", line: typed.trimStart() }); // its end as he typed it
  else send({ ...sayMessage(text, composer.ref, composer.quote), to: log.agent() });
  composer.setRef(null);
});
$("input").addEventListener("input", () => grow($("input"))); // to 6 lines, then it scrolls
$("input").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    $("composer").requestSubmit();
  }
});
$("stop").addEventListener("click", () => send({ type: "cancel" }));

// Highlight-to-ask (16d's rules, on this page since commit 21c). ★ It fills the message box and never sends.
const composer = createChip({ chip: $("chip"), line: $("chip-text"), whole: $("chip-whole"), input: $("input") });
$("chip-remove").addEventListener("click", (e) => {
  e.preventDefault(); // it's in the summary: taking the chip out doesn't open it
  composer.setRef(null);
  $("input").focus();
});
async function toMessageBox() { // the orchestrator's window, at its message box
  $("drawer").hidden = true;
  if (!win.open || log.agent() !== ORCHESTRATOR) await openWindow(ORCHESTRATOR);
  pickTab(true);
}
const asksAt = new CSSStyleSheet(); // the button's place: numbers only, in a constructed sheet (the CSP)
document.adoptedStyleSheets = [...document.adoptedStyleSheets, asksAt];
createAsk({
  doc: document, win: window, button: $("ask"), composer, can: () => can().live, open: toMessageBox,
  host: () => (win.open ? win : document.body), place: (x, y) => asksAt.replaceSync(`#ask { left: ${x}px; top: ${y}px; }`),
});

// Adding files (14b's rules, on this page since commit 21c): the result shows in the orchestrator's Activity.
const uploads = createUploads({
  doc: document, hint: $("drop-hint"), button: $("attach"), input: $("files"), can, ready: toMessageBox,
  say: (text) => log.aside(text), send: postFile(() => new XMLHttpRequest(), () => new FormData(), () => session.token(), () => project),
});

// The session ------------------------------------------------------------------------------------------------
function showBanner(text, canTakeOver = true) {
  $("banner-text").textContent = text;
  $("takeover").hidden = !canTakeOver;
  $("banner").hidden = false;
}

function onHello(m) {
  const first = project === null;
  const moved = project !== m.project;
  if (moved) {
    project = m.project;
    agents = [];
    missed = new Set();
    graphText = "";
    if (win.open) win.close();
    $("checkup").close();
    cards.clear(); // ★ nothing of the other project stays: this one's own come right after
    questions.close();
    asked.clear();
    fixing.clear();
    streaming = null;
    lastAgents = null;
    replaying = !first;
    composer.setRef(null); // what it's about is in the other project
    waits = { items: [], without_you: [] };
    showDecisions();
  }
  role = m.role;
  $("project-name").textContent = m.project;
  document.title = `daedalus · ${m.project}`;
  renderProjects(m.projects);
  onMeter(m.meter);
  if (role === "readonly") showBanner("Another tab has this session. This tab is read-only until you take over.");
  else $("banner").hidden = true;
  setEnabled();
  const mine = early.filter((x) => x.project === project);
  early = [];
  for (const x of mine) handlers[x.type](x);
  loadGraph();
  if (moved && !first && route(window.location.pathname).view === "plan") go("/plans"); // that plan is another project's
  else showView();
}

function onProjects(m) { // what goes on in the others, while this one is open
  renderProjects(m.projects);
  $("elsewhere").textContent = m.waiting ? String(m.waiting) : "";
  $("elsewhere").hidden = !m.waiting;
  $("project").title = m.said;
  $("project").setAttribute("aria-label", [project, m.said].filter(Boolean).join(". "));
  setEnabled();
}

const handlers = {
  projects: onProjects,
  plans_changed: plansMoved,
  runs_changed: plansMoved,
  versions_changed: () => versions.moved(),
  hello: onHello,
  meter: onMeter,
  status: (m) => {
    if (!m.talk) log.endOutput();
    if (m.busy && !busy) count.start();
    busy = m.busy;
    talk = m.talk;
    replaying = false;
    setEnabled();
  },
  activity: onActivity,
  agents: onAgents,
  token: onToken,
  message_done: (m) => {
    if (!streaming) return;
    if (m.taken_back) { // ★ cut off, or out of date before it was done: he isn't left reading it
      streaming = null;
      log.setTail(null);
      return;
    }
    streaming.done = true;
    log.refresh().then(replyLanded);
  },
  card: onCard,
  card_done: onCardDone,
  drafts_waiting: onDrafts,
  confirm_request: onConfirm,
  confirm_done: (m) => closeQuestion(m.id),
  error: (m) => {
    lint.free(); // nothing it asked for was started
    versions.told(m.message);
    aside(m.message);
  },
  action_done: (m) => {
    if (newAgent.done(m, textOf(m.html))) {
      if (m.ok) loadGraph(); // what it's for, so it sits near that
    } else if (newProject.done(m, textOf(m.html))) return; // the server opens it
    else if (checkup.done(m, textOf(m.html)) || planCheckup.done(m, textOf(m.html))) return;
    else if (fixing.has(m.id)) {
      lint.say(fixing.get(m.id), m.ok ? "" : textOf(m.html));
      fixing.delete(m.id);
    } else if (m.id === "checked") {
      if (m.ok) openNote.again();
      else openNote.told(textOf(m.html));
      log.refresh();
    } else if (m.id.startsWith("undo-")) {
      const text = textOf(m.html);
      if (log.agent()) log.aside(text); // in the window it was pressed in, with the diff if it couldn't
      if (!m.ok) openNote.told(text);
      else openNote.again();
      log.refresh();
    } else if (asked.has(m.id)) {
      const item = asked.get(m.id);
      asked.delete(m.id);
      if (!places.done(item, m.ok, textOf(m.html)) && !m.ok) aside(textOf(m.html));
    } else if (plans.done(m.name, m.ok, textOf(m.html))) plansMoved();
    else if (!m.ok) aside(textOf(m.html));
  },
  notice: (m) => {
    const text = textOf(m.html);
    if (talk && m.level === "info" && text && !replaying && log.agent() === ORCHESTRATOR) log.output(text); // a plan is running, and this is its log
    else aside(text);
    if (m.level !== "ended") return;
    ended = true;
    setEnabled();
  },
};

function attach(sock) {
  ws = sock;
  replaying = true;
  let opened = false;
  sock.addEventListener("open", () => { opened = true; });
  sock.addEventListener("message", (e) => {
    const m = JSON.parse(e.data);
    if (m.v === V && handlers[m.type]) handlers[m.type](m);
  });
  sock.addEventListener("close", (e) => {
    if (sock !== ws) return;
    role = null;
    closeQuestion();
    setEnabled();
    const why = whyClosed({ opened, code: e.code });
    if (!ended || e.code >= 4000) showBanner(why.text, why.again);
  });
}

$("takeover").addEventListener("click", (e) => {
  if (!e.isTrusted) return; // ★ take_over only from a real click
  cards.clear();
  questions.close();
  showDecisions();
  session.takeOver(e);
});

const session = createSession({
  loc: window.location, storage: window.sessionStorage, history: window.history, channel: new BroadcastChannel(CHANNEL),
  makeSocket: () => new WebSocket(`ws://${window.location.host}/ws`), onSocket: attach,
  onNoToken: () => {
    role = null;
    setEnabled();
    showBanner(OLD_PAGE, false);
  },
});
session.start();
