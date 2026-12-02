// The daedalus page (commit 14a). It shows what the server sends and sends what Mohamed types; it decides nothing.
// ★ It inserts HTML only from the server's renderer (message_done, notice). While a reply streams, it's shown as
// text (textContent), and the rendered HTML replaces it when the reply ends.
import { CHANNEL, askForToken, shareToken, takeToken } from "./token.js";
import { complete, matches } from "./complete.js";
import { controls } from "./session.js";
import { initPanels } from "./panels.js";

const V = 1;
const $ = (id) => document.getElementById(id);
const els = {
  log: $("log"), input: $("input"), form: $("composer"), send: $("send"), stop: $("stop"), meter: $("meter"),
  project: $("project-name"), shared: $("shared"), projects: $("projects"), coding: $("coding"),
  banner: $("banner"), bannerText: $("banner-text"), takeover: $("takeover"), suggest: $("suggest"),
  dialog: $("confirm"), dialogForm: $("confirm-form"), prompt: $("confirm-prompt"), text: $("confirm-text"),
  choices: $("confirm-choices"),
};

let token = takeToken(window.location, window.sessionStorage, window.history);
const tokenChannel = new BroadcastChannel(CHANNEL);
let ws = null;
let role = null;
let commands = [];
let busy = false;
let ended = false;
let current = null; // the model call being streamed: {box, content, reasoning, reasoningText, footer}
let openConfirm = null;
let project = null;
let actionSeq = 0;

async function api(path, init = {}) {
  // The panels' reads: every /api request carries the token (the page's static files need none).
  const r = await fetch(path, { ...init, headers: { ...(init.headers || {}), Authorization: `Bearer ${token}` } });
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

const panels = initPanels({ api, sendAction, canAct: () => controls({ role, ended, busy }).actions });

function line(text, cls = "line") {
  const div = document.createElement("div");
  div.className = cls;
  div.textContent = text;
  els.log.appendChild(div);
  scroll();
  return div;
}

function serverHtml(html, cls) {
  // Only ever HTML the server rendered and escaped (web/render.py).
  const div = document.createElement("div");
  div.className = cls;
  div.innerHTML = html;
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
  current = null;
  scroll();
}

function onTool(m) {
  const div = document.createElement("div");
  div.className = "tool mono " + (m.ok ? "ok" : "refused");
  div.textContent = m.label + (m.detail ? (m.ok ? "  · " : "  ✗ ") + m.detail : "");
  if (m.output.length) {
    const pre = document.createElement("pre");
    pre.textContent = m.output.join("\n");
    div.appendChild(pre);
  }
  els.log.appendChild(div);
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
  commands = m.commands;
  els.project.textContent = m.project;
  document.title = `daedalus · ${m.project}`;
  els.meter.textContent = m.meter.text;
  els.coding.hidden = !m.coding;
  els.coding.textContent = m.coding ? `coding on ${m.coding}` : "";
  renderProjects(m);
  panels.onHello(m, projectChanged);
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
  if (!c.completion) els.suggest.hidden = true;
  if (!c.actions) for (const b of document.querySelectorAll("[data-action], #panel input, #panel button.small")) {
    b.disabled = true;
  }
  for (const b of els.projects.querySelectorAll("button")) b.disabled = b.classList.contains("active") || !c.actions;
  panels.setEnabled();
}

function onConfirm(m) {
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
  if (openConfirm === id || id === null) {
    openConfirm = null;
    if (els.dialog.open) els.dialog.close();
  }
}

const handlers = {
  hello: onHello,
  token: onToken,
  usage: onUsage,
  message_done: onDone,
  tool_call: onTool,
  meter: (m) => { els.meter.textContent = m.text; },
  confirm_request: onConfirm,
  confirm_done: (m) => closeConfirm(m.id),
  status: (m) => { busy = m.busy; setEnabled(); },
  context_changed: () => panels.onContextChanged(),
  reads_changed: () => panels.onReadsChanged(),
  plans_changed: (m) => panels.onPlansChanged(m),
  action_done: (m) => panels.onActionDone(m),
  error: (m) => line(m.message, "line error"),
  notice: (m) => {
    serverHtml(m.html, "notice " + m.level);
    if (m.level === "ended") {
      ended = true;
      setEnabled();
    }
  },
};

function send(obj) {
  if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ v: V, ...obj }));
}

function sendCommand(text) {
  line(text, "msg user mono");
  send({ type: "command", line: text });
}

function connect(takeOver = false) {
  if (!token) {
    role = null;
    setEnabled();
    showBanner("No token, and no other open tab of this server shared one: open the URL `daedalus ui` printed.", false);
    return;
  }
  ws = new WebSocket(`ws://${window.location.host}/ws`);
  ws.addEventListener("open", () => ws.send(JSON.stringify({ v: V, type: "auth", token, take_over: takeOver })));
  ws.addEventListener("message", (e) => {
    const m = JSON.parse(e.data);
    if (m.v !== V) return;
    const h = handlers[m.type];
    if (h) h(m);
  });
  ws.addEventListener("close", (e) => {
    role = null;
    closeConfirm(null);
    setEnabled();
    if (e.code === 4409) showBanner("Another tab took over this session.");
    else if (e.code === 4401) showBanner("Not authorized: open the URL `daedalus ui` printed.", false);
    else if (!ended) showBanner("Disconnected from the daedalus server.", true);
  });
}

els.takeover.addEventListener("click", () => {
  if (ws) ws.close();
  els.log.replaceChildren();
  connect(true);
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

function showSuggestions() {
  const found = controls({ role, ended, busy }).completion ? matches(els.input.value, commands) : [];
  els.suggest.replaceChildren();
  els.suggest.hidden = found.length === 0 || found.length === commands.length;
  for (const c of found.slice(0, 12)) {
    const li = document.createElement("li");
    li.textContent = c;
    li.addEventListener("mousedown", (e) => {
      e.preventDefault();
      els.input.value = c + " ";
      showSuggestions();
      els.input.focus();
    });
    els.suggest.appendChild(li);
  }
}

els.input.addEventListener("input", showSuggestions);
els.input.addEventListener("keydown", (e) => {
  if (e.key === "Tab" && els.input.value.startsWith("/") && controls({ role, ended, busy }).completion) {
    e.preventDefault();
    els.input.value = complete(els.input.value, commands);
    showSuggestions();
  } else if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    els.form.requestSubmit();
  }
});

els.form.addEventListener("submit", (e) => {
  e.preventDefault();
  const text = els.input.value.trim();
  if (!text || !controls({ role, ended, busy }).send) return;
  els.input.value = "";
  showSuggestions();
  if (text.startsWith("/")) {
    sendCommand(text);
  } else {
    line(text, "msg user");
    send({ type: "say", text });
  }
});

async function start() {
  if (!token) token = await askForToken(tokenChannel, window.sessionStorage); // from a tab already open
  shareToken(tokenChannel, token); // and this tab answers the next one
  connect(false);
}

start();

// Uploads (commit 14b): drop files on the chat or the panel. Each goes to /api/upload on its own, streamed, and the
// server runs /add on it; /add's own lines arrive in the chat as for a typed /add.
const hint = document.getElementById("drop-hint");
let dragDepth = 0;

function uploadOne(file) {
  return new Promise((resolve) => {
    const status = line(`uploading ${file.name} …`, "line upload mono");
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/upload");
    xhr.setRequestHeader("Authorization", `Bearer ${token}`);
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
