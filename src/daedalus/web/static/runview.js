// The Runs and Worktrees tabs (commit 14c): the run list, the live view of the run this server owns, check-ins as
// panels, and worktree diff, merge and drop. ★ Every action is a slash command the server runs through the
// registry; ★ everything from a run (output, tool arguments, diffs) is inserted as text (textContent), never HTML.
// The only HTML inserted is an action's server-rendered output.
import { choiceButtons, dropEnabled, guardRows, runOffers, safeAnswer } from "./runs.js";
import { card, checklist, section, sentences, viewSource } from "./fold.js";

const $ = (id) => document.getElementById(id);

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined && text !== null) e.textContent = String(text);
  return e;
}

function button(label, cls, onClick) {
  const b = el("button", cls, label);
  b.type = "button";
  b.dataset.action = "";
  b.addEventListener("click", onClick);
  return b;
}

function money(x) {
  return `$${Number(x || 0).toFixed(4)}`;
}

export function initRuns({ api, sendAction, canAct, answer, decline, stop, onCheckinShown }) {
  const els = {
    live: $("live"), runs: $("runs-list"), wtList: $("wt-list"), wtDiff: $("wt-diff"), wtResult: $("wt-result"),
    wtPanel: $("wt-panel"),
  };
  let live = null; // {head, meter, iterations, tasks: task -> {line, current}}
  // ★ Several agents may run and ask at once (commit 18c), so everything is kept by task or by the question's id.
  const pending = new Map(); // `${kind}/${task}` -> the progress data its panel shows
  const openPanels = new Map(); // confirm id -> its box
  const dropTyped = new Map();

  // The live view --------------------------------------------------------------------------------------
  function startLive(data) {
    els.live.hidden = false;
    els.live.replaceChildren();
    const head = el("div", "live-head");
    const title = el("div", "live-title", `${data.plan} · ${data.branch}`);
    const tasks = el("div", "live-task mono");
    const meter = el("div", "live-meter mono usage", "");
    const stopBtn = button("Stop", "danger small", () => stop());
    stopBtn.title = "end the run as interrupted, after metering what streamed (like Ctrl-C); Resume picks it up";
    head.append(title, tasks, meter, stopBtn);
    const iterations = el("div", "iterations");
    els.live.append(head, iterations);
    live = { runId: data.run_id, head, tasksEl: tasks, meter, stopBtn, iterations, tasks: new Map() };
  }

  function taskView(task) {
    const key = task || "";
    if (!live.tasks.has(key)) {
      const line = el("div");
      live.tasksEl.appendChild(line);
      live.tasks.set(key, { line, current: null });
    }
    return live.tasks.get(key);
  }

  function iterationBlock(data) {
    if (!live) startLive({ plan: data.task, branch: "", run_id: data.run_id });
    const t = taskView(data.task);
    if (t.current) t.current.box.open = false;
    const box = el("details", "iteration");
    box.open = true;
    const summary = el("summary", "mono", `${data.agent ? `${data.agent} · ${data.task} · ` : ""}iteration ${data.n} of ${data.of} · ${money(data.spent)} of $${Number(data.budget).toFixed(2)}`);
    const tools = el("details", "tools");
    const toolsSummary = el("summary", "muted", "tool calls (0)");
    const toolList = el("div", "tool-list mono");
    tools.append(toolsSummary, toolList);
    const outputs = el("div", "run-outputs");
    const result = el("div", "iteration-result");
    box.append(summary, tools, outputs, result);
    live.iterations.appendChild(box);
    t.current = { box, summary, toolsSummary, toolList, outputs, result, count: 0 };
  }

  function onTool(m) {
    const c = live && (live.tasks.get(m.task) ?? (m.task ? null : [...live.tasks.values()].at(-1)))?.current; // a goal has no task
    if (!c) return false;
    c.count += 1;
    c.toolsSummary.textContent = `tool calls (${c.count})`;
    const line = el("div", `tool ${m.ok ? "ok" : "refused"}`, m.label + (m.detail ? (m.ok ? "  · " : "  ✗ ") + m.detail : ""));
    c.toolList.appendChild(line);
    if (m.output && m.output.length) {
      const out = el("pre", "run-output mono", m.output.join("\n")); // ★ text, never HTML
      const wrap = el("div", "");
      wrap.append(el("div", "muted mono", m.label), out);
      c.outputs.appendChild(wrap);
    }
    return true;
  }

  function iterationDone(d) {
    if (!live || !taskView(d.task).current) iterationBlock({ ...d, of: "?", spent: 0, budget: 0 });
    const c = taskView(d.task).current;
    c.summary.textContent += ` · ${d.done ? "done" : "not done"}`;
    c.result.replaceChildren();
    c.result.appendChild(el("div", "it-summary", d.summary));
    if (d.verdict) c.result.appendChild(el("div", d.done ? "it-verdict ok" : "it-verdict warn", d.verdict));
    if (d.asked) c.result.appendChild(el("div", "it-verdict warn", `asked ${d.asked}: the run waits for /answer`));
    if (d.output) {
      const out = el("details", "check-output");
      out.append(el("summary", "muted", `check output (${d.guards_table.done_when})`), el("pre", "run-output mono", d.output));
      c.result.appendChild(out);
    }
    if (!d.asked) {
      const table = el("table", "guards mono");
      for (const [label, value, held] of guardRows(d.guards_table, d.guards)) {
        const tr = el("tr", held === true ? "held" : held === false ? "failed" : "");
        tr.append(el("th", "", label), el("td", "", held === true ? "✓" : held === false ? "✗" : ""), el("td", "", value));
        table.appendChild(tr);
      }
      c.result.appendChild(table);
    }
    const log = el("a", "wikilink", `log: ${d.log}`); // opens in the drawer
    log.href = "#";
    log.dataset.link = d.log;
    c.result.appendChild(log);
  }

  function onProgress(m) {
    const d = m.data || {};
    if (m.kind === "run") startLive(d);
    else if (m.kind === "task") {
      if (!live) startLive({ plan: d.plan, branch: "", run_id: d.run_id });
      taskView(d.task).line.textContent = `${d.agent ? `${d.agent} · ` : ""}${d.task} · ${d.summary} · ${d.used} of ${d.max_iterations} iterations used · ` +
        `${money(d.cost)} of $${Number(d.budget).toFixed(2)}`;
    } else if (m.kind === "iteration_start") iterationBlock(d);
    else if (m.kind === "iteration") iterationDone(d);
    else if (m.kind === "checkin" || m.kind === "satisfied" || m.kind === "merge") pending.set(`${m.kind}/${d.task || ""}`, d);
  }

  // Check-ins as panels ---------------------------------------------------------------------------------
  function diffPre(text) {
    const pre = el("pre", "diff mono");
    for (const line of String(text || "").split("\n")) {
      const kind = line.startsWith("+") && !line.startsWith("+++") ? "add" : line.startsWith("-") && !line.startsWith("---")
        ? "del" : line.startsWith("@@") ? "head" : "same";
      pre.appendChild(el("div", `diff-${kind}`, line));
    }
    return pre;
  }

  function panelBody(panel, m) {
    const body = el("div", "panel-body");
    const d = pending.get(`${panel}/${m.task}`);
    if (m.task) body.appendChild(el("div", "panel-why", m.heading));
    if (panel === "checkin" && d) {
      body.appendChild(el("div", "panel-why", `check-in (${d.why}) · iteration ${d.iteration} of ${d.max_iterations} · ` +
        `${money(d.spent)} of $${Number(d.budget).toFixed(2)}`));
      body.appendChild(el("div", "", `last: ${d.last_summary}`));
      if (d.kind === "config") {
        body.appendChild(el("div", "muted", `net change of ${d.config_changed.join(", ")} against the task's start:`));
        body.appendChild(d.net_config_diff.trim() ? diffPre(d.net_config_diff) : el("div", "muted", "(none)"));
      } else {
        body.appendChild(el("pre", "mono muted", d.diff_stat));
      }
      if (d.note) body.appendChild(el("div", "warn", d.note));
      if (d.tests_modified && d.tests_modified.length) {
        body.appendChild(el("div", "warn", `existing tests modified: ${d.tests_modified.join(", ")}`));
        body.appendChild(diffPre(d.tests_diff));
      }
    } else if (panel === "satisfied" && d) {
      body.appendChild(el("div", "panel-why", `${d.task} says the goal already holds at ${d.sha12}`));
      body.appendChild(el("div", "", `evidence: ${d.evidence}`));
      const list = el("ul", "mono");
      for (const g of d.guards) list.appendChild(el("li", g.held ? "ok" : "warn", `${g.held ? "✓" : "✗"} ${g.name}: ${g.detail}`));
      body.appendChild(list);
    } else if (panel === "question") {
      for (const f of m.facts) body.appendChild(el("div", "", f));
    } else if (panel === "merge" && d) {
      for (const line of d.lines) body.appendChild(el("div", "mono", line));
    }
    body.appendChild(el("div", "prompt mono muted", m.prompt));
    return body;
  }

  function showPanel(m) {
    closePanel(m.id);
    const host = m.panel === "merge" ? els.wtPanel : (live ? live.head.parentElement : els.live);
    if (m.panel !== "merge") els.live.hidden = false;
    const box = el("div", `confirm-panel panel-${m.panel}`);
    box.tabIndex = -1;
    box.appendChild(panelBody(m.panel, m));
    const row = el("div", "panel-buttons");
    if (m.choices.length === 0) { // free text (a redirect's guidance)
      const input = el("input", "panel-text");
      input.type = "text";
      input.placeholder = m.panel === "answer" ? "your answer" : "guidance for the next iteration";
      const send = button("Send", "", () => { if (input.value.trim()) answer(m.id, input.value.trim()); });
      input.addEventListener("keydown", (e) => { if (e.key === "Enter") send.click(); });
      row.append(input, send);
    } else {
      for (const b of choiceButtons(m.panel, m.choices)) row.appendChild(button(b.label, b.value === "s" || b.value === "n" ? "danger" : "", () => answer(m.id, b.value)));
    }
    box.appendChild(row);
    box.addEventListener("keydown", (e) => {
      if (e.key !== "Escape") return;
      e.preventDefault();
      const safe = safeAnswer(m.choices); // ★ no to this question; the other agents go on
      if (safe !== null) answer(m.id, safe);
      else if (!m.task) decline();
    });
    host.appendChild(box);
    box.focus();
    openPanels.set(m.id, box);
    if (["checkin", "satisfied", "question"].includes(m.panel)) onCheckinShown();
    return true;
  }

  function closePanel(id = null) { // null: every one
    for (const [key, node] of [...openPanels]) {
      if (id !== null && key !== id) continue;
      node.remove();
      openPanels.delete(key);
    }
  }

  // The run list ----------------------------------------------------------------------------------------
  async function loadRuns() {
    const r = await api("/api/runs");
    els.runs.replaceChildren();
    if (r.ready.length) {
      const s = section(document, { title: r.ready_title, count: r.ready.length, open: true });
      for (const p of r.ready) {
        const c = card(document, { title: p.line, summary: p.run_blocked || "", pills: [], ref: { kind: "plan", id: p.id } },
          (body) => {
            const run = button("Run", "", () => sendAction("run", { plan: p.plan }));
            run.disabled = !canAct() || !!p.run_blocked;
            body.append(run, viewSource(document, JSON.stringify(p, null, 2)));
          });
        s.body.appendChild(c.box);
      }
      els.runs.appendChild(s.box);
    }
    const s = section(document, { title: r.runs_title, count: r.runs.length, open: true });
    for (const run of r.runs) {
      const offer = runOffers(run);
      const c = card(document, { title: run.line, summary: run.stop_text || offer.note || offer.hint || run.branch,
        pills: run.here ? ["live here"] : [], cls: `status-${run.status}`, ref: { kind: "run", id: run.id } }, (body) => {
        for (const t of run.tasks) {
          const tc = card(document, { title: t.sentence, summary: "", pills: [], ref: { kind: "task", id: `${run.id}/${t.id}` } }, (tb) => {
            if (t.iteration_sentences.length) {
              tb.append(sentences(document, t.iteration_sentences, "",
                (i) => ({ kind: "iteration", id: `${run.id}/${t.id}/${i + 1}`, title: `${t.id} iteration ${i + 1}` })));
            }
            if (t.guards.length) tb.append(checklist(document, t.guards));
            if (t.log) {
              const log = el("a", "wikilink", t.log); // opens in the drawer
              log.href = "#";
              log.dataset.link = t.log;
              tb.append(log);
            }
          });
          body.appendChild(tc.box);
        }
        if (offer.resume) {
          const b = button("Resume", "", () => sendAction("resume", { plan: run.plan }));
          b.disabled = !canAct() || !!offer.blocked;
          if (offer.blocked) body.appendChild(el("div", "why", offer.blocked));
          if (offer.hint) body.appendChild(el("div", "why", offer.hint));
          body.appendChild(b);
        } else if (offer.note) {
          body.appendChild(el("div", run.failed ? "why warn" : "why", offer.note));
        }
        body.appendChild(viewSource(document, JSON.stringify(run, null, 2)));
      });
      s.body.appendChild(c.box);
    }
    els.runs.appendChild(s.box);
  }

  // Worktrees -------------------------------------------------------------------------------------------
  async function loadWorktrees() {
    const r = await api("/api/worktrees");
    els.wtList.replaceChildren();
    if (!r.worktrees.length) els.wtList.appendChild(el("p", "muted", r.empty_text));
    for (const w of r.worktrees) {
      const c = card(document, { title: w.line, summary: w.branch || w.path, pills: [], ref: { kind: "worktree", id: w.slug || w.path } },
        (body) => {
          if (w.slug && w.state === "ok") {
            const row = el("div", "panel-buttons");
            row.appendChild(button("Diff", "quiet", () => showDiff(w.slug)));
            const merge = button("Merge", "", () => sendAction("wt_merge", { slug: w.slug }));
            merge.disabled = !canAct() || !w.ahead || !!w.task; // a task joins its plan by itself
            row.appendChild(merge);
            if (w.needs_force) {
              const input = el("input", "panel-text mono");
              input.placeholder = `type ${w.branch} to drop unmerged work`;
              input.value = dropTyped.get(w.slug) || "";
              const drop = button("Drop", "danger", () => sendAction("wt_drop", { slug: w.slug, typed: input.value }));
              const sync = () => { dropTyped.set(w.slug, input.value); drop.disabled = !canAct() || !dropEnabled(w, input.value); };
              input.addEventListener("input", sync);
              sync();
              row.append(input, drop);
            } else {
              const drop = button("Drop", "danger", () => {
                if (drop.dataset.armed) sendAction("wt_drop", { slug: w.slug });
                else { drop.dataset.armed = "1"; drop.textContent = `Drop ${w.branch}?`; }
              });
              drop.disabled = !canAct();
              row.appendChild(drop);
            }
            body.appendChild(row);
          }
          body.appendChild(viewSource(document, JSON.stringify(w, null, 2)));
        });
      els.wtList.appendChild(c.box);
    }
  }

  async function showDiff(slug) {
    els.wtDiff.replaceChildren(el("p", "muted", "loading…"));
    const d = await api(`/api/wt_diff?slug=${encodeURIComponent(slug)}`);
    els.wtDiff.replaceChildren(el("h3", "", `agent/${slug} against HEAD`));
    if (!d.files.length) els.wtDiff.appendChild(el("p", "muted", "no changes"));
    for (const f of d.files) {
      const box = el("details", "diff-file");
      box.open = true;
      box.appendChild(el("summary", "mono", f.path + (f.truncated ? " (cut)" : "")));
      const pre = el("pre", "diff mono");
      for (const line of f.lines) pre.appendChild(el("div", `diff-${line.kind}`, line.text)); // ★ text, never HTML
      box.appendChild(pre);
      els.wtDiff.appendChild(box);
    }
    if (d.cut) {
      els.wtDiff.appendChild(el("p", "warn", `The diff is cut at ${Math.round(d.cap / 1024)} KB.` +
        (d.left_out.length ? ` Not shown: ${d.left_out.join(", ")}` : "")));
    }
  }

  return {
    live: () => live !== null,
    onProgress,
    onTool,
    onUsage(m) { if (live) live.meter.textContent = m.line; },
    onConfirm(m) { return ["checkin", "satisfied", "guidance", "merge", "question", "answer"].includes(m.panel) ? showPanel(m) : false; },
    onConfirmDone(id) { closePanel(id); },
    onBusy(busy) {
      if (!busy && live) {
        live.stopBtn.remove();
        live = null;
        loadRuns().catch(() => {});
      }
    },
    async refresh() {
      for (const r of await Promise.allSettled([loadRuns(), loadWorktrees()])) {
        if (r.status === "rejected") console.error("daedalus runs panel:", r.reason);
      }
    },
    onActionDone(m) {
      if (m.name === "wt_merge" || m.name === "wt_drop") {
        els.wtResult.className = `action-result ${m.ok ? "ok" : "failed"}`;
        els.wtResult.innerHTML = m.html; // server-rendered command output
        loadWorktrees().catch(() => {});
        loadRuns().catch(() => {});
      } else if (!m.ok && m.html) {
        const note = el("div", "action-result failed");
        note.innerHTML = m.html; // server-rendered: why Run or Resume was refused
        els.runs.prepend(note);
      }
    },
  };
}
