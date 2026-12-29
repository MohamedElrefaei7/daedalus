// An agent's window (commit 17b; its layout is 20.0's): what was said, as reading text, and what was done, in groups of
// steps. ★ Every action is in the window, in its real order: a group only folds what's next to each other. ★ Everything
// came from a model, a note or a run, so every string is set with textContent and never parsed as HTML.
import { mark } from "./ask.js";
import { arrange, button, el } from "./dom.js";

const KINDS = { write: "write", ask: "ask", answer: "ask" };
const isBad = (e) => e.outcome === "refused" || e.outcome === "failed";

// The window's blocks, from its entries in order. Pure. A run of steps is one block; so is an event turn, whose own line
// stands for it. What's said, and a short line, are blocks of their own. The server says which is which (`show`).
export function blocks(entries) {
  const out = [];
  const turns = new Map();
  for (const e of entries) {
    if (e.show === "none") continue;
    if (e.turn && e.turn !== e.span) {
      if (turns.has(e.turn)) turns.get(e.turn).steps.push(e);
      else {
        const b = { kind: "steps", key: e.turn, steps: [e], head: null, part: "" };
        turns.set(e.turn, b);
        out.push(b);
      }
    } else if (e.turn) {
      if (turns.has(e.turn)) turns.get(e.turn).head = e;
      else {
        const b = { kind: "steps", key: e.turn, steps: [], head: e, part: "" };
        turns.set(e.turn, b);
        out.push(b);
      }
    } else if (e.show === "step") {
      const last = out[out.length - 1];
      if (last && last.kind === "steps" && !turns.has(last.key) && last.part === e.part) last.steps.push(e);
      else out.push({ kind: "steps", key: e.span, steps: [e], head: null, part: e.part });
    } else out.push({ kind: e.show, key: e.span, entry: e });
  }
  return out;
}

// A group's closed line, in the server's words. ★ A step that failed or was refused is said here.
export function groupLine(b, words) {
  const bad = b.steps.filter(isBad);
  const own = b.head && b.head.lines.length ? b.head.lines[0].text : "";
  const how = new Set(bad.map((e) => e.outcome)).size > 1 ? words.mixed : bad.length ? words[bad[0].outcome] : "";
  const n = b.steps.length;
  const doing = own || (n ? b.steps[n - 1].doing : b.head.label);
  if (!n || (own && !bad.length)) return doing;
  const text = bad.length ? words[n === 1 ? "bad_one" : "bad_many"] : words[n === 1 ? "one" : "many"];
  return text.replace("{n}", n).replace("{bad}", bad.length).replace("{how}", how).replace("{doing}", () => doing);
}

export function stepNode(doc, e, { onUndo, onNote } = {}) {
  const box = el(doc, "div", `st act-${KINDS[e.kind] || (e.kind === "say" || e.kind === "state" ? "say" : "read")}${isBad(e) ? " bad" : ""}`);
  box.append(el(doc, "b", "", e.verb), el(doc, "span", "", ` ${e.rest}`));
  let code = null;
  for (const l of e.lines) {
    if (l.cls === "code" || l.cls === "add" || l.cls === "del") {
      if (!code) box.append(code = el(doc, "div", "code mono"));
      code.append(el(doc, "div", l.cls, l.text));
    } else {
      code = null;
      box.append(el(doc, "div", l.cls, l.text));
    }
  }
  if (e.ref && onNote) box.append(button(doc, "Open", "btn", () => onNote(e.ref))); // a note an agent wrote
  if (e.undo && onUndo) box.append(button(doc, "Undo", "btn", () => onUndo(e.undo)));
  return box;
}

function sayNode(doc, e, about) { // what he said and its answer are one entry, so each line is its own reference
  const box = el(doc, "div", "say");
  e.lines.forEach((l, i) => box.append(about(el(doc, "div", l.cls === "you" ? "u" : l.cls, l.text), e, i)));
  return box;
}

// Scroll only when already at the bottom: Mohamed reading back is never moved.
export const atBottom = (log) => log.scrollHeight - log.scrollTop - log.clientHeight < 60;

// The top of an agent's window (commit 25d): what it's doing now, the last things it did, and "Every step", closed until he opens it. The
// orchestrator's window has none of it: there everything is the conversation. ★ Closed is only out of sight: the steps are all there.
export function createGlance({ doc, box, now, lately, every, steps, log }) {
  const show = (open) => {
    steps.hidden = !open;
    every.setAttribute("aria-expanded", String(open));
    if (open) log.scrollTop = log.scrollHeight; // the newest are at the end
  };
  every.addEventListener("click", () => show(steps.hidden));
  return {
    open(on, whole = false) { // `on`: this window has one. `whole`: he came for one of its steps
      box.hidden = !on;
      now.textContent = "";
      lately.replaceChildren();
      show(!on || whole);
    },
    say(text) { if (now.textContent !== text) now.textContent = text; },
    set(got) { // what the server says it did, newest first
      if (box.hidden) return;
      every.textContent = got.every;
      const lines = got.lately.length ? got.lately : [got.nothing_yet];
      if (lines.join("\n") === [...lately.children].map((li) => li.textContent).join("\n")) return;
      lately.replaceChildren(...lines.map((t) => el(doc, "li", "", t)));
    },
  };
}

export function createLog({ doc, log, fetchEntries, onUndo, onNote, folded = () => false, onLoaded = () => {} }) {
  let agent = null;
  let entries = []; // in order, whole
  let words = null;
  let earlier = "";
  let tail = null; // the reply being streamed
  let asides = 0;
  let output = null; // what a running plan prints: one closed line, however much it is
  let made = new Map(); // block key -> {node, sig, summary, steps: span -> {node, sig}}
  let toggled = new Map(); // block key -> {open, bad}: what he did himself
  let cursor = { event: 0, row: 0 };
  let running = null;
  let again = false;

  function keepingPlace(change) {
    const end = atBottom(log);
    change();
    if (end) log.scrollTop = log.scrollHeight;
  }

  function place(e, byTime) { // one entry per action or message, however often it comes
    const i = entries.findIndex((x) => x.span === e.span);
    if (i >= 0) entries[i] = e;
    else {
      const at = byTime ? entries.findIndex((x) => Date.parse(x.at) > Date.parse(e.at)) : -1;
      entries.splice(at < 0 ? entries.length : at, 0, e);
    }
  }

  // What he can ask about: this entry, by the server's own id for it. The page never counts.
  const about = (node, e, i = 0) => mark(node, "message", `${agent}/${e.span}${i ? `#${i}` : ""}`, e.lines[i]?.text || `${e.verb} ${e.rest}`);

  function group(b) {
    const v = made.get(b.key)?.summary ? made.get(b.key) : { node: el(doc, "details", "steps"), summary: el(doc, "summary"), box: el(doc, "div"), steps: new Map() };
    if (!v.node.children.length) {
      v.node.append(v.summary, v.box);
      v.summary.addEventListener("click", () => toggled.set(b.key, { open: !v.node.open, bad: v.bad }));
    }
    const steps = new Map(b.steps.map((e) => {
      const sig = JSON.stringify(e);
      const was = v.steps.get(e.span);
      return [e.span, was && was.sig === sig ? was : { sig, node: about(stepNode(doc, e, { onUndo, onNote }), e) }];
    }));
    v.steps = steps;
    v.bad = b.steps.filter(isBad).length;
    arrange(v.box, [...steps.values()].map((s) => s.node));
    const line = groupLine(b, words);
    if (v.summary.textContent !== line) v.summary.textContent = line;
    const his = toggled.get(b.key);
    // ★ A failed step is never inside a group that closed by itself; one that fails after he closed it opens it again.
    v.node.open = his && his.bad >= v.bad ? his.open : v.bad > 0 || !folded(agent);
    v.node.className = `steps${v.bad ? " bad" : ""}${b.steps.length ? "" : " bare"}`;
    return v;
  }

  function printed(b) {
    const was = made.get(b.key);
    const v = was || { node: el(doc, "details", "steps"), line: el(doc, "summary"), box: el(doc, "div", "code mono") };
    if (!was) v.node.append(v.line, v.box);
    for (const l of b.entry.lines.slice(v.box.children.length)) v.box.append(el(doc, "div", "", l.text));
    const n = b.entry.lines.reduce((sum, l) => sum + l.text.split("\n").length, 0);
    v.line.textContent = words.output.replace("{n}", n);
    return v;
  }

  function render() {
    const next = new Map();
    for (const b of blocks(entries)) {
      if (b.kind === "steps") next.set(b.key, group(b));
      else if (b.kind === "output") next.set(b.key, printed(b));
      else {
        const sig = JSON.stringify(b.entry);
        const was = made.get(b.key);
        const text = b.entry.lines.map((l) => l.text).join("\n");
        next.set(b.key, was && was.sig === sig ? was : { sig, node: b.kind === "say" ? about(sayNode(doc, b.entry, about), b.entry) :
          el(doc, "div", b.kind === "line" ? "aside" : text.includes("\n") ? "aside mono" : "aside", text) });
      }
    }
    made = next;
    const nodes = [...made.values()].map((v) => v.node);
    if (earlier) nodes.unshift(el(doc, "div", "aside", earlier));
    if (!nodes.length && !tail && words) nodes.push(el(doc, "div", "aside", words.empty));
    if (tail) nodes.push(tail);
    arrange(log, nodes);
  }

  let wanted = ""; // the try its first page must reach back to

  async function load() {
    const mine = agent;
    const got = await fetchEntries(mine, cursor, wanted);
    if (mine !== agent) return; // another window opened meanwhile
    cursor = { event: got.event, row: got.row };
    words = got.words;
    earlier = got.earlier || earlier;
    for (const e of got.entries) place(e, false);
    for (const m of got.messages || []) place(m, true); // it's where it was sent
    keepingPlace(render);
    onLoaded(got);
  }

  function refresh() {
    if (!agent) return Promise.resolve();
    if (running) { // one at a time, and once more for what came meanwhile
      again = true;
      return running;
    }
    running = load().catch(() => {}).finally(() => {
      running = null;
      if (again) {
        again = false;
        refresh();
      }
    });
    return running;
  }

  return {
    refresh,
    agent: () => agent,
    async open(slug, part = "") { // `part`: the try to open it at
      agent = slug;
      entries = [];
      made = new Map();
      toggled = new Map();
      tail = null;
      output = null;
      earlier = "";
      cursor = { event: 0, row: 0 };
      wanted = part;
      log.replaceChildren();
      await refresh();
      log.scrollTop = log.scrollHeight;
      if (!part || agent !== slug) return;
      const at = blocks(entries).find((b) => b.part === part);
      if (at) {
        toggled.set(at.key, { open: true, bad: at.steps.filter(isBad).length });
        render();
        made.get(at.key).node.scrollIntoView({ block: "start" });
      } else if (words) this.aside(words.gone);
    },
    close() { agent = null; },
    aside(text) { // what the session itself says: a command's output, a refusal
      asides += 1;
      entries.push({ span: `aside-${asides}`, at: new Date().toISOString(), show: "aside", turn: "", lines: [{ cls: "aside", text }] });
      keepingPlace(render);
      const entry = entries[entries.length - 1];
      return (now) => { // the same line, said again
        entry.lines = [{ cls: "aside", text: now }];
        keepingPlace(render);
      };
    },
    output(text) { // a running plan's own messages: the agents' windows and the list say the same, readably
      if (!output) {
        output = { span: `output-${asides += 1}`, at: new Date().toISOString(), show: "output", turn: "", lines: [] };
        entries.push(output);
      }
      output.lines.push({ cls: "code", text });
      if (words) keepingPlace(render);
    },
    endOutput() { output = null; },
    setTail(node) {
      tail = node;
      keepingPlace(render);
    },
    keepingPlace,
  };
}
