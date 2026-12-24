// The workspace (commit 17b): the page Mohamed watches his agents on. It draws what the server sends and decides
// nothing. ★ Everything on it is text (textContent); the drawer's note is the one piece of server-rendered HTML
// (drawer.js). ★ Each control sends what the old page's does, so it goes through the same command layer and checks.
import { CHANNEL } from "./token.js";
import { V, createSession } from "./boot.js";
import { buildCard, statusLabel } from "./cards.js";
import { controls } from "./session.js";
import { titleWithBadge } from "./runs.js";
import { createQuestions } from "./questions.js";
import { createAnswered, createItems } from "./items.js";
import { initDrawer } from "./drawer.js";
import { createFeed } from "./feed.js";
import { createGraph, symbol } from "./graph.js";
import { atBottom, createLog } from "./windows.js";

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
let adding = null; // the agent being added: {id, said}
const cards = new Map(); // unanswered action cards, by id
const act = (name, args) => { if (can().live) send({ type: "action", id: `w${Date.now()}`, name, args }); };
const items = createItems(document, $("items"), act,
  (id, answer) => { if (can().live) send({ type: "confirm_response", id, answer }); }); // the list that waits for him
const answered = createAnswered(document, $("answered-list"), { act, openNote: (ref) => openNote(ref) });
const can = () => controls({ role, ended, busy, talk });

function send(obj) {
  if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ v: V, ...obj }));
}

async function api(path) {
  const r = await fetch(path, { headers: { Authorization: `Bearer ${session.token()}` } });
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(body.error || `${r.status}`);
  return body;
}

// The graph -------------------------------------------------------------------------------------------------
const still = window.matchMedia("(prefers-reduced-motion: reduce)");
const feed = createFeed(() => performance.now());
const openNote = initDrawer({ doc: document, win: window, api });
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
  onNote: (ref) => openNote(ref),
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
  graph.frame(dt);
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
document.fonts.load("16px Michroma", "CODER").catch(() => {});
symbol(document, $("logo"));

// The top bar and the cards ----------------------------------------------------------------------------------
function onMeter(bar) {
  $("up").textContent = bar.up;
  $("down").textContent = bar.down;
  $("session").textContent = bar.session;
  $("session-bar").value = bar.share;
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
      if (!p.active && can().actions) send({ type: "command", line: `/vault ${p.name}` });
    });
    return b;
  });
  const classic = el("a", "", "The classic page");
  classic.href = "/classic";
  classic.append(el("small", "", "Context, reads, plans, runs, worktrees and lint"));
  const add = el("button", "", "Add an agent");
  add.type = "button";
  add.append(el("small", "", "Makes its note and opens it in Obsidian"));
  const form = el("form", "add");
  const name = el("input");
  const make = el("button", "btn", "Add");
  const said = el("small");
  form.hidden = true;
  name.placeholder = "What it's called";
  name.setAttribute("aria-label", "What the new agent is called");
  name.maxLength = 40;
  form.append(name, make, said);
  add.addEventListener("click", (e) => {
    e.stopPropagation();
    form.hidden = false;
    name.focus();
  });
  form.addEventListener("click", (e) => e.stopPropagation());
  form.addEventListener("submit", (e) => { // ★ only a real submit: the command writes a note
    e.preventDefault();
    if (!e.isTrusted || !name.value.trim() || !can().actions) return;
    adding = { id: `a${Date.now()}`, said };
    send({ type: "action", id: adding.id, name: "agent_new", args: { name: name.value.trim() } });
    name.value = "";
  });
  $("project-menu").replaceChildren(...items, add, form, classic);
}

$("project").addEventListener("click", (e) => {
  e.stopPropagation();
  const open = $("project-menu").hidden;
  $("project-menu").hidden = !open;
  $("project").setAttribute("aria-expanded", String(open));
});
document.addEventListener("click", closeMenu);
document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeMenu(); });

const agentCards = new Map();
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
  const was = agents.map((a) => a.slug).join();
  agents = m.agents;
  $("count").textContent = m.count;
  $("behind").textContent = m.behind;
  $("behind").hidden = !m.behind;
  if (was !== agents.map((a) => a.slug).join()) {
    agentCards.clear();
    $("cards").replaceChildren(...agents.map((a) => {
      const box = el("button", "agent");
      box.type = "button";
      const parts = { name: el("b"), specialty: el("span", "dim"), doing: el("span", "doing"), state: el("span"), lint: el("span", "dim") };
      box.append(...Object.values(parts));
      box.addEventListener("click", () => openWindow(a.slug));
      agentCards.set(a.slug, parts);
      return box;
    }));
  }
  for (const a of agents) {
    const c = agentCards.get(a.slug);
    for (const k of ["name", "specialty", "doing", "state", "lint"]) c[k].textContent = a[k];
    c.doing.title = a.doing;
    c.state.className = a.tone;
  }
  $("waiting-title").textContent = m.waiting_text;
  const end = atBottom($("log")); // the list above it changes its height, so it would stop following
  items.update(m.items);
  answered.update(m.without_you);
  $("answered-title").textContent = `Answered without you (${m.without_you.length})`;
  $("brief").textContent = m.brief;
  showExtras();
  if (end) $("log").scrollTop = $("log").scrollHeight;
  document.title = titleWithBadge(`daedalus · ${project}`, document.hidden && m.waiting > 0);
  graph.setAgents(agents);
}
document.addEventListener("visibilitychange", () => { if (!document.hidden && project) document.title = `daedalus · ${project}`; });

// The windows ------------------------------------------------------------------------------------------------
const win = $("window");
const log = createLog({
  doc: document, log: $("log"),
  onUndo: (id) => { if (can().live) send({ type: "action", id: `undo-${id}`, name: "undo", args: { id } }); },
  onNote: (ref) => openNote(ref),
  fetchEntries: (agent, at) => api(`/api/transcript?agent=${encodeURIComponent(agent)}&event=${at.event}&row=${at.row}`),
});

async function openWindow(slug) {
  const a = agents.find((x) => x.slug === slug);
  if (!a) return;
  $("window-name").textContent = a.name;
  $("window-about").textContent = a.about;
  $("composer").hidden = slug !== ORCHESTRATOR; // ★ every other window is view only; the server refuses too
  if (!win.open) win.showModal();
  const loading = log.open(slug);
  setEnabled();
  if (slug === ORCHESTRATOR) $("input").focus();
  await loading;
  if (log.agent() === slug && !$("log").childElementCount) $("log").append(el("div", "empty", "It hasn't done anything in this project yet."));
}
$("window-close").addEventListener("click", () => win.close());
win.addEventListener("close", () => { log.close(); streaming = null; });
win.addEventListener("click", (e) => { if (e.target === win) win.close(); }); // the backdrop

function aside(text) { // what the session itself says: a command's output, a refusal
  if (!text || replaying) return;
  if (log.agent() === ORCHESTRATOR) log.append(el("div", "aside", text));
}

function onToken(m) {
  if (m.kind !== "content" || log.agent() !== ORCHESTRATOR) return;
  if (!streaming || !streaming.box.isConnected) {
    streaming = { box: el("div", "streaming"), done: false };
    log.append(streaming.box);
  }
  streaming.box.append(m.text); // a text node
}
function replyLanded() { // the transcript has the reply now, so the streamed copy goes
  if (streaming && streaming.done) {
    streaming.box.remove();
    streaming = null;
  }
}

function setEnabled() {
  const c = can();
  $("input").disabled = !c.input;
  $("send").disabled = !c.send;
  $("stop").hidden = !c.stop || log.agent() !== ORCHESTRATOR; // the others are view only
  for (const b of $("project-menu").querySelectorAll("button")) b.disabled = b.dataset.active === "true" || !c.actions;
  for (const v of cards.values()) {
    if (!v.refresh) v.show.disabled = !c.actions;
    else {
      v.cancel.disabled = !c.actions;
      v.refresh();
      if (!c.actions) v.doIt.disabled = true;
    }
  }
  questions.setEnabled(c.live);
  items.setEnabled(c.live); // an agent may be waiting, so these don't wait for the plan
  answered.setEnabled(c.live);
  showExtras();
}

function showExtras() { // the orchestrator's window only
  const here = log.agent() === ORCHESTRATOR;
  $("waiting").hidden = !here || (!cards.size && !questions.count() && !items.count());
  $("brief").hidden = !here || !$("brief").textContent;
  $("answered").hidden = !here || !answered.count();
}

// What waits for Mohamed: action cards, the loop's check-ins, and any other question a command asks.
function onCard(m) {
  const view = buildCard(document, m, (msg) => { if (can().actions) send(msg); });
  cards.set(m.id, view);
  $("waiting-list").append(view.box);
  setEnabled();
}

function onCardDone(m) {
  const view = cards.get(m.id);
  if (!view) return;
  cards.delete(m.id);
  view.box.remove();
  const heading = view.box.querySelector(".card-heading").textContent;
  aside(`${statusLabel(m.status)}: ${heading}\n${textOf(m.html)}`);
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
    box.remove();
    setEnabled();
  });
  box.append(el("div", "card-heading", m.text), show);
  cards.set(m.id, { box, show });
  $("waiting-list").append(box);
  setEnabled();
}

function onConfirm(m) {
  if (m.item) return; // it's in the list
  $("waiting-list").prepend(questions.add(m));
  setEnabled();
}

function closeQuestion(id = null) {
  questions.close(id);
  setEnabled();
}

$("composer").addEventListener("submit", (e) => {
  e.preventDefault();
  const text = $("input").value.trim();
  if (!text || !can().send) return;
  $("input").value = "";
  if (text.startsWith("/")) send({ type: "command", line: text });
  else send({ type: "say", text, to: log.agent() });
});
$("input").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    $("composer").requestSubmit();
  }
});
$("stop").addEventListener("click", () => send({ type: "cancel" }));

// The session ------------------------------------------------------------------------------------------------
function showBanner(text, canTakeOver = true) {
  $("banner-text").textContent = text;
  $("takeover").hidden = !canTakeOver;
  $("banner").hidden = false;
}

function onHello(m) {
  if (project !== m.project) {
    project = m.project;
    agents = [];
    missed = new Set();
    graphText = "";
    if (win.open) win.close();
  }
  role = m.role;
  $("project-name").textContent = m.project;
  document.title = `daedalus · ${m.project}`;
  renderProjects(m.projects);
  onMeter(m.meter.bar);
  if (role === "readonly") showBanner("Another tab has this session. This tab is read-only until you take over.");
  else $("banner").hidden = true;
  setEnabled();
  const mine = early.filter((x) => x.project === project);
  early = [];
  for (const x of mine) handlers[x.type](x);
  loadGraph();
}

const handlers = {
  hello: onHello,
  meter: (m) => onMeter(m.bar),
  status: (m) => { busy = m.busy; talk = m.talk; replaying = false; setEnabled(); },
  activity: onActivity,
  agents: onAgents,
  token: onToken,
  message_done: () => {
    if (!streaming) return;
    streaming.done = true;
    log.refresh().then(replyLanded);
  },
  card: onCard,
  card_done: onCardDone,
  drafts_waiting: onDrafts,
  confirm_request: onConfirm,
  confirm_done: (m) => closeQuestion(m.id),
  error: (m) => {
    if (adding) adding.said.textContent = m.message;
    adding = null;
    aside(m.message);
  },
  action_done: (m) => {
    if (adding && adding.id === m.id) adding.said.textContent = textOf(m.html);
    else if (m.id.startsWith("undo-")) {
      log.append(el("div", "aside", textOf(m.html))); // in the window it was pressed in, with the diff if it couldn't
      log.refresh();
    } else if (!m.ok) aside(textOf(m.html));
    adding = null;
  },
  notice: (m) => {
    aside(textOf(m.html));
    if (m.level !== "ended") return;
    ended = true;
    setEnabled();
  },
};

function attach(sock) {
  ws = sock;
  replaying = true;
  sock.addEventListener("message", (e) => {
    const m = JSON.parse(e.data);
    if (m.v === V && handlers[m.type]) handlers[m.type](m);
  });
  sock.addEventListener("close", (e) => {
    if (sock !== ws) return;
    role = null;
    closeQuestion();
    setEnabled();
    if (e.code === 4409) showBanner("Another tab took over this session.");
    else if (e.code === 4401) showBanner("Not authorized: asking the other open tabs for the token…", false);
    else if (!ended) showBanner("Disconnected from the daedalus server.", true);
  });
}

$("takeover").addEventListener("click", (e) => {
  if (!e.isTrusted) return; // ★ take_over only from a real click
  cards.clear();
  questions.close();
  $("waiting-list").replaceChildren();
  session.takeOver(e);
});

const session = createSession({
  loc: window.location, storage: window.sessionStorage, history: window.history, channel: new BroadcastChannel(CHANNEL),
  makeSocket: () => new WebSocket(`ws://${window.location.host}/ws`), onSocket: attach,
  onNoToken: () => {
    role = null;
    setEnabled();
    showBanner("No token, and no other open tab of this server shared one: open the URL `daedalus ui` printed.", false);
  },
});
session.start();
