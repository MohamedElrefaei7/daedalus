// The daedalus page (commit 14a). It shows what the server sends and sends what Mohamed types; it decides nothing.
// ★ It inserts HTML only from the server's renderer (message_done, notice). While a reply streams, it's shown as
// text (textContent), and the rendered HTML replaces it when the reply ends.
import { CHANNEL } from "./token.js";
import { V, createSession } from "./boot.js";
import { buildCard, statusLabel } from "./cards.js";
import { controls } from "./session.js";
import { initPanels } from "./panels.js";
import { initRuns } from "./runview.js";
import { titleWithBadge } from "./runs.js";
import { initLint } from "./lintview.js";
import { chipLabel, commonContainer, fillAsk, refOf, sayMessage, stampMessage } from "./ask.js";
import { toolLine } from "./chatlines.js";
import { initLayout } from "./layout.js";

const $ = (id) => document.getElementById(id);
const els = {
  log: $("log"), input: $("input"), form: $("composer"), send: $("send"), stop: $("stop"), meter: $("meter"),
  project: $("project-name"), shared: $("shared"), projects: $("projects"), coding: $("coding"),
  banner: $("banner"), bannerText: $("banner-text"), takeover: $("takeover"),
  dialog: $("confirm"), dialogForm: $("confirm-form"), prompt: $("confirm-prompt"), text: $("confirm-text"),
  choices: $("confirm-choices"),
  chip: $("ref-chip"), chipText: $("ref-chip-text"), chipRemove: $("ref-chip-remove"), askFloat: $("ask-float"),
};

let ws = null;
let role = null;
const cards = new Map(); // action cards in the chat, by id: their views, until they're settled
let busy = false;
let ended = false;
let current = null; // the model call being streamed: {box, content, reasoning, reasoningText, footer}
let openConfirm = null;
let project = null;
let actionSeq = 0;

async function api(path, init = {}) {
  // The panels' reads: every /api request carries the token (the page's static files need none).
  const r = await fetch(path, { ...init, headers: { ...(init.headers || {}), Authorization: `Bearer ${session.token()}` } });
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(body.error || `${r.status}`);
  return body;
}

function sendAction(name, args) {
  // ★ A panel never changes anything itself: the server runs this as a slash command through the registry.
  if (!controls({ role, ended, busy }).actions) return;
  actionSeq += 1;
  send({ type: "action", id: `a${actionSeq}`, name, args });
}

let pickerSeq = 0;
function askPicker(text) {
  // The Context tab's prompt bar (commit 16b): its own message, answered in the tab, never in the chat.
  pickerSeq += 1;
  send({ type: "picker_ask", id: `p${pickerSeq}`, text });
}
const panels = initPanels({ api, sendAction, askPicker, canAct: () => controls({ role, ended, busy }).actions });
let baseTitle = "daedalus";
let unseen = false; // a check-in waits and this tab hasn't been seen since (the ● in the title)
function retitle() {
  document.title = titleWithBadge(baseTitle, unseen);
}
document.addEventListener("visibilitychange", () => {
  if (!document.hidden && unseen) {
    unseen = false;
    retitle();
  }
});
const lintTab = initLint({ api, openNote: (ref) => panels.openNote(ref) });
document.querySelector('#tabs .tab[data-tab="lint"]').addEventListener("click", () => lintTab.load().catch(() => {}));
for (const b of document.querySelectorAll('#tabs .tab[data-tab="runs"], #tabs .tab[data-tab="worktrees"]')) {
  b.addEventListener("click", () => runs.refresh());
}
const runs = initRuns({
  api, sendAction, canAct: () => controls({ role, ended, busy }).actions,
  answer: (id, text) => send({ type: "confirm_response", id, answer: text }),
  decline: () => send({ type: "cancel" }), // Escape: the prompt's safe answer (14b A2)
  stop: () => send({ type: "cancel" }), // Stop: like Ctrl-C, metered, resumable
  onCheckinShown: () => {
    panels.showTab("runs");
    if (document.hidden) {
      unseen = true;
      retitle();
    }
  },
});

function line(text, cls = "line") {
  const div = document.createElement("div");
  div.className = cls;
  div.textContent = text;
  els.log.appendChild(div);
  scroll();
  return div;
}

function htmlDiv(html, cls) {
  // Only ever HTML the server rendered and escaped (web/render.py).
  const div = document.createElement("div");
  div.className = cls;
  div.innerHTML = html;
  return div;
}

function serverHtml(html, cls) {
  const div = htmlDiv(html, cls);
  els.log.appendChild(div);
  scroll();
  return div;
}

function scroll() {
  els.log.scrollTop = els.log.scrollHeight;
}

function startCall() {
  const box = document.createElement("div");
  box.className = "msg assistant";
  const reasoning = document.createElement("details");
  reasoning.className = "reasoning";
  const summary = document.createElement("summary");
  summary.textContent = "reasoning";
  const reasoningText = document.createElement("div");
  reasoningText.className = "reasoning-text";
  reasoning.append(summary, reasoningText);
  reasoning.hidden = true;
  const content = document.createElement("div");
  content.className = "content streaming";
  const footer = document.createElement("div");
  footer.className = "usage mono";
  box.append(reasoning, content, footer);
  els.log.appendChild(box);
  current = { box, content, reasoning, summary, reasoningText, footer };
  return current;
}

function onToken(m) {
  const c = current || startCall();
  if (m.kind === "reasoning") {
    c.reasoning.hidden = false;
    c.reasoningText.textContent += m.text;
  } else {
    c.content.textContent += m.text;
  }
  scroll();
}

function onUsage(m) {
  const c = current || startCall();
  c.footer.textContent = m.line; // the same meter line the REPL prints
}

function onDone(m) {
  const c = current || startCall();
  c.content.classList.remove("streaming");
  if (m.html) {
    c.content.innerHTML = m.html; // server-rendered: escaped, links limited to http, https, mailto
  } else if (!c.content.textContent.trim()) {
    c.content.remove();
  }
  if (!c.reasoning.hidden) {
    c.summary.textContent = `reasoning, ${m.reasoning_tokens.toLocaleString()} tokens`;
  }
  stampMessage(c.box, m, "DeepSeek's reply"); // commit 16e: the server's id, the same after a reload
  current = null;
  scroll();
}

function onTool(m) {
  // Commit 16e: one collapsed line, the server's sentence and mark; the raw call behind its chevron (chatlines.js).
  els.log.appendChild(toolLine(document, m).box);
  scroll();
}

function renderProjects(m) {
  els.shared.replaceChildren();
  const shared = document.createElement("li");
  shared.className = "vault shared";
  shared.textContent = m.shared;
  shared.title = "the shared vault: practices and lessons, always read";
  els.shared.appendChild(shared);
  els.projects.replaceChildren();
  for (const proj of m.projects) {
    const li = document.createElement("li");
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "vault" + (proj.active ? " active" : "") + (proj.pulled ? " pulled" : "");
    btn.textContent = proj.name + (proj.pulled ? "  (pulled)" : "");
    btn.title = proj.active ? "the active project" : `switch to ${proj.name} (/vault ${proj.name}: a fresh conversation)`;
    btn.disabled = proj.active || !controls({ role, ended, busy }).actions;
    btn.addEventListener("click", () => sendCommand(`/vault ${proj.name}`));
    li.appendChild(btn);
    els.projects.appendChild(li);
  }
}

function onHello(m) {
  const projectChanged = project !== null && project !== m.project;
  project = m.project;
  role = m.role;
  els.project.textContent = m.project;
  baseTitle = `daedalus · ${m.project}`;
  retitle();
  els.meter.textContent = m.meter.text;
  els.coding.hidden = !m.coding;
  els.coding.textContent = m.coding ? `coding on ${m.coding}` : "";
  renderProjects(m);
  panels.onHello(m, projectChanged);
  runs.refresh();
  if (role === "readonly") {
    showBanner("Another tab has this session. This tab is read-only until you take over.");
  } else {
    els.banner.hidden = true;
  }
  setEnabled();
}

function showBanner(text, canTakeOver = true) {
  els.bannerText.textContent = text;
  els.takeover.hidden = !canTakeOver;
  els.banner.hidden = false;
}

function setEnabled() {
  // ★ A tab without the session can't act: everything is disabled here, not just refused by the server.
  const c = controls({ role, ended, busy });
  els.input.disabled = !c.input;
  els.send.disabled = !c.send;
  els.stop.hidden = !c.stop;
  for (const v of cards.values()) {
    v.cancel.disabled = !c.actions;
    if (c.actions) v.refresh();
    else v.doIt.disabled = true;
  }
  if (!c.actions) for (const b of document.querySelectorAll("[data-action], #panel input, #panel button.small")) {
    b.disabled = true;
  }
  for (const b of els.projects.querySelectorAll("button")) b.disabled = b.classList.contains("active") || !c.actions;
  panels.setEnabled();
}

function onConfirm(m) {
  if (runs.onConfirm(m)) return; // a check-in, a question, a redirect's guidance, or a merge: a panel, not the modal
  openConfirm = m.id;
  els.prompt.textContent = m.prompt;
  els.choices.replaceChildren();
  els.text.value = "";
  const free = m.choices.length === 0;
  els.text.hidden = !free;
  const answers = free ? [["OK", null]] : m.choices.map((c) => [c, c]);
  for (const [label, value] of answers) {
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = label;
    b.addEventListener("click", () => answer(value === null ? els.text.value : value));
    els.choices.appendChild(b);
  }
  if (!els.dialog.open) els.dialog.showModal();
  if (free) els.text.focus();
}

function answer(text) {
  if (openConfirm === null) return;
  send({ type: "confirm_response", id: openConfirm, answer: text });
}

function closeConfirm(id) {
  runs.onConfirmDone(id);
  if (openConfirm === id || id === null) {
    openConfirm = null;
    if (els.dialog.open) els.dialog.close();
  }
}

const handlers = {
  hello: onHello,
  token: onToken,
  usage: (m) => { onUsage(m); runs.onUsage(m); },
  message_done: onDone,
  tool_call: (m) => { if (!runs.onTool(m)) onTool(m); }, // in a live run: inside its iteration
  meter: (m) => { els.meter.textContent = m.text; },
  confirm_request: onConfirm,
  confirm_done: (m) => closeConfirm(m.id),
  status: (m) => { busy = m.busy; setEnabled(); runs.onBusy(m.busy); },
  run_progress: (m) => {
    if (m.kind === "run") panels.showTab("runs");
    runs.onProgress(m);
  },
  runs_changed: () => runs.refresh(),
  context_changed: () => panels.onContextChanged(),
  reads_changed: () => panels.onReadsChanged(),
  plans_changed: (m) => panels.onPlansChanged(m),
  action_done: (m) => (["run", "resume", "wt_merge", "wt_drop"].includes(m.name) ? runs.onActionDone(m) : panels.onActionDone(m)),
  picker_progress: (m) => panels.onPickerProgress(m),
  picker_done: (m) => panels.onPickerDone(m),
  card: onCard,
  said: onSaid,
  drafts_waiting: onDraftsWaiting,
  card_done: onCardDone,
  error: (m) => line(m.message, "line error"),
  notice: (m) => {
    serverHtml(m.html, "notice " + m.level);
    if (m.level === "ended") {
      ended = true;
      setEnabled();
    }
  },
};

// Action cards (commit 16a): only Mohamed's click here completes one; typing "yes" is just a message to DeepSeek.
function onCard(m) {
  const view = buildCard(document, m, (msg) => {
    if (controls({ role, ended, busy }).actions) send(msg);
  });
  cards.set(m.id, view);
  els.log.appendChild(view.box);
  setEnabled();
  scroll();
}

function onSaid(m) {
  // Commit 16e: Mohamed's message as the server took it, with its id: a reload or a take-over replays it.
  const box = line(m.text, "msg user");
  stampMessage(box, m, `your message: ${m.text.slice(0, 60)}`);
  if (m.ref) {
    const about = document.createElement("div");
    about.className = "ref-line";
    about.textContent = `about ${chipLabel(m.ref)}`;
    box.append(about);
  }
}

function onDraftsWaiting(m) {
  // More drafts than get a card each: one card counts them; its button asks the server for their cards.
  const box = document.createElement("div");
  box.className = "card open drafts";
  const text = document.createElement("div");
  text.className = "card-heading";
  text.textContent = m.text;
  const show = document.createElement("button");
  show.type = "button";
  show.textContent = `Show ${m.count === 1 ? "it" : `all ${m.count}`}`;
  show.addEventListener("click", (e) => {
    if (!e.isTrusted || !controls({ role, ended, busy }).actions) return;
    show.disabled = true;
    send({ type: "show_drafts", id: m.id });
  });
  box.append(text, show);
  els.log.appendChild(box);
  scroll();
}

function onCardDone(m) {
  const view = cards.get(m.id);
  if (!view) return;
  cards.delete(m.id);
  view.box.classList.remove("open");
  view.box.classList.add("settled", m.status);
  for (const b of view.box.querySelectorAll("button, input")) b.disabled = true;
  view.result.hidden = false;
  const label = document.createElement("div");
  label.className = "card-status";
  label.textContent = statusLabel(m.status);
  view.result.replaceChildren(label, htmlDiv(m.html, "card-output")); // server-rendered, like a notice
  scroll();
}

function send(obj) {
  if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ v: V, ...obj }));
}

function sendCommand(text) {
  line(text, "msg user mono");
  send({ type: "command", line: text });
}

function noToken() {
  role = null;
  setEnabled();
  showBanner("No token, and no other open tab of this server shared one: open the URL `daedalus ui` printed.", false);
}

function attach(sock) {
  // The socket's handlers. Start-up and authentication are boot.js's (createSession), which sends only auth.
  ws = sock;
  sock.addEventListener("message", (e) => {
    const m = JSON.parse(e.data);
    if (m.v !== V) return;
    const h = handlers[m.type];
    if (h) h(m);
  });
  sock.addEventListener("close", (e) => {
    if (sock !== ws) return; // a socket this tab already replaced
    role = null;
    closeConfirm(null);
    setEnabled();
    if (e.code === 4409) showBanner("Another tab took over this session.");
    else if (e.code === 4401) showBanner("Not authorized: asking the other open tabs for the token…", false);
    else if (!ended) showBanner("Disconnected from the daedalus server.", true);
  });
}

els.takeover.addEventListener("click", (e) => {
  if (!e.isTrusted) return; // ★ take_over only from a real click
  els.log.replaceChildren();
  session.takeOver(e);
});

els.stop.addEventListener("click", () => send({ type: "cancel" }));

els.dialogForm.addEventListener("submit", (e) => {
  e.preventDefault();
  if (!els.text.hidden) answer(els.text.value);
});
els.dialog.addEventListener("cancel", (e) => {
  e.preventDefault(); // Escape declines: the server reads an empty answer as the prompt's default "no"
  send({ type: "cancel" });
});

// ★ Commit 16a: Mohamed talks, DeepSeek acts. The box completes nothing and suggests no command; a line that starts
// with / is still sent as a command (the REPL's fallback, undocumented here).
els.input.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    els.form.requestSubmit();
  }
});

els.form.addEventListener("submit", (e) => {
  e.preventDefault();
  const text = els.input.value.trim();
  if (!text || !controls({ role, ended, busy }).send) return;
  els.input.value = "";
  if (text.startsWith("/")) {
    sendCommand(text);
  } else {
    send(sayMessage(text, composer.ref)); // the server echoes it back (said), with its id
  }
  composer.setRef(null);
  els.input.rows = 2;
});

// Highlight-to-ask (commit 16d). ★ Ask sends nothing: it fills the input and attaches the chip (ask.js).
const composer = {
  input: els.input,
  ref: null,
  submit: () => els.form.requestSubmit(), // what Send does; ★ Ask never calls it (ask.test.mjs)
  setRef(ref) {
    this.ref = ref;
    els.chip.hidden = !ref;
    els.chipText.textContent = ref ? chipLabel(ref) : "";
  },
};
els.chipRemove.addEventListener("click", () => composer.setRef(null));

const askSheet = new CSSStyleSheet(); // the Ask button's position: numbers only, in a constructed sheet (the CSP)
document.adoptedStyleSheets = [...document.adoptedStyleSheets, askSheet];
let asking = null; // {text, ref} while the Ask button shows

function hideAsk() {
  asking = null;
  els.askFloat.hidden = true;
}

function selectionAsk() {
  const sel = document.getSelection();
  const text = sel && !sel.isCollapsed ? sel.toString().trim() : "";
  const box = text ? commonContainer(sel.anchorNode, sel.focusNode) : null;
  if (!box || !sel.rangeCount) return hideAsk();
  const r = sel.getRangeAt(sel.rangeCount - 1).getBoundingClientRect();
  const x = Math.round(Math.min(window.innerWidth - 60, Math.max(0, r.right + 4)));
  const y = Math.round(Math.min(window.innerHeight - 30, Math.max(0, r.bottom + 4)));
  askSheet.replaceSync(`#ask-float { left: ${x}px; top: ${y}px; }`);
  asking = { text, ref: refOf(box) };
  els.askFloat.hidden = false;
}

document.addEventListener("selectionchange", () => {
  if (!asking && document.getSelection()?.isCollapsed) return;
  selectionAsk();
});
els.askFloat.addEventListener("mousedown", (e) => e.preventDefault()); // keep the selection
els.askFloat.addEventListener("click", () => {
  if (!asking) return;
  fillAsk(composer, asking.text, asking.ref);
  els.input.rows = Math.min(8, els.input.value.split("\n").length); // the quote in view, the caret after it
  document.getSelection()?.removeAllRanges();
  hideAsk();
});

initLayout({ doc: document, win: window });

const session = createSession({
  loc: window.location, storage: window.sessionStorage, history: window.history, channel: new BroadcastChannel(CHANNEL),
  makeSocket: () => new WebSocket(`ws://${window.location.host}/ws`), onSocket: attach, onNoToken: noToken,
});
session.start();

// Uploads (commit 14b): drop files on the chat or the panel. Each goes to /api/upload on its own, streamed, and the
// server runs /add on it; /add's own lines arrive in the chat as for a typed /add.
const hint = document.getElementById("drop-hint");
let dragDepth = 0;

function uploadOne(file) {
  return new Promise((resolve) => {
    const status = line(`uploading ${file.name} …`, "line upload mono");
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/upload");
    xhr.setRequestHeader("Authorization", `Bearer ${session.token()}`);
    xhr.upload.addEventListener("progress", (e) => {
      if (e.lengthComputable) status.textContent = `uploading ${file.name} … ${Math.round((100 * e.loaded) / e.total)}%`;
    });
    xhr.addEventListener("load", () => {
      let body = {};
      try { body = JSON.parse(xhr.responseText); } catch { /* not JSON */ }
      status.textContent = xhr.status === 200 ? `uploaded ${file.name}` : `${file.name} wasn't added: ${body.error || xhr.status}`;
      if (xhr.status !== 200) status.className = "line error";
      resolve();
    });
    xhr.addEventListener("error", () => { status.textContent = `${file.name}: the upload failed`; status.className = "line error"; resolve(); });
    const form = new FormData();
    form.append("file", file, file.name);
    xhr.send(form);
  });
}

async function uploadAll(files) {
  for (const f of files) {
    if (!controls({ role, ended, busy }).actions) {
      line(`${f.name} wasn't sent: ${role === "live" ? "wait for the current reply or command" : "this tab doesn't have the session"}`, "line error");
      continue;
    }
    await uploadOne(f); // one at a time, each with its own result
  }
}

for (const zone of [document.querySelector("main"), document.getElementById("panel")]) {
  zone.addEventListener("dragenter", (e) => { e.preventDefault(); dragDepth += 1; hint.hidden = !controls({ role, ended, busy }).actions; });
  zone.addEventListener("dragover", (e) => e.preventDefault());
  zone.addEventListener("dragleave", () => { dragDepth = Math.max(0, dragDepth - 1); if (!dragDepth) hint.hidden = true; });
  zone.addEventListener("drop", (e) => {
    e.preventDefault();
    dragDepth = 0;
    hint.hidden = true;
    if (e.dataTransfer && e.dataTransfer.files.length) uploadAll([...e.dataTransfer.files]);
  });
}

// Commit 17b: the workspace's Plans button links here. ★ It opens a view and nothing else (14c A1).
if (window.location.hash === "#plans") panels.showTab("plans");
