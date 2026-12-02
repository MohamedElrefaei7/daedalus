// The Lint tab (commit 15): the findings of `daedalus lint`, filtered by severity and check. Lint only reads, so
// this tab only reads too: each finding opens its note in the drawer, or in Obsidian through the app's own link,
// and the fix is Mohamed's, in Obsidian. Everything shown is text (textContent).
const $ = (id) => document.getElementById(id);

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined && text !== null) e.textContent = String(text);
  return e;
}

// Which findings a filter shows (a plain function, tested with node).
export function filterFindings(findings, severity, check) {
  return findings.filter((f) => (!severity || f.severity === severity) && (!check || f.check === check));
}

export function initLint({ api, openNote }) {
  const els = { list: $("lint-list"), summary: $("lint-summary"), severity: $("lint-severity"), check: $("lint-check"),
    all: $("lint-all"), rerun: $("lint-rerun") };
  let findings = [];

  function render() {
    const shown = filterFindings(findings, els.severity.value, els.check.value);
    els.list.replaceChildren();
    let last = null;
    for (const f of shown) {
      const where = `${f.vault}:${f.path}`;
      if (where !== last) {
        els.list.appendChild(el("div", "lint-file mono", where));
        last = where;
      }
      const row = el("div", `lint-row ${f.severity}`);
      row.append(el("span", `lint-sev ${f.severity}`, f.severity), el("span", "mono", ` ${f.check}`),
        el("span", "muted", f.line ? ` line ${f.line}` : ""));
      row.appendChild(el("div", "", f.message));
      row.appendChild(el("div", "why", `fix: ${f.fix}`));
      const links = el("div", "panel-buttons");
      if (f.ref) {
        const open = el("button", "small", "open");
        open.type = "button";
        open.addEventListener("click", () => openNote(f.ref));
        links.appendChild(open);
      }
      if (f.obsidian && f.obsidian.startsWith("obsidian://open?path=")) { // ★ the app's own link, by path
        const obs = el("button", "small", "Obsidian");
        obs.type = "button";
        obs.addEventListener("click", () => { window.location.href = f.obsidian; });
        links.appendChild(obs);
      }
      row.appendChild(links);
      els.list.appendChild(row);
    }
    if (!shown.length) els.list.appendChild(el("p", "muted", findings.length ? "nothing matches the filter" : "no findings"));
  }

  async function load() {
    els.summary.textContent = "linting…";
    const r = await api(`/api/lint?all=${els.all.checked ? 1 : 0}`);
    findings = r.findings;
    els.summary.textContent = `${r.all ? "every project" : r.project} · ${r.summary} · lint only reads`;
    const checks = [...new Set(findings.map((f) => f.check))].sort();
    const keep = els.check.value;
    els.check.replaceChildren(el("option", "", "all checks"));
    els.check.firstChild.value = "";
    for (const c of checks) {
      const o = el("option", "", c);
      o.value = c;
      els.check.appendChild(o);
    }
    els.check.value = checks.includes(keep) ? keep : "";
    render();
  }

  els.severity.addEventListener("change", render);
  els.check.addEventListener("change", render);
  els.rerun.addEventListener("click", () => load().catch((e) => { els.summary.textContent = String(e.message || e); }));
  els.all.addEventListener("change", () => load().catch(() => {}));
  return { load };
}
