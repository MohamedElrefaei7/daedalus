// The Lint tab (commit 15): the findings of `daedalus lint`, filtered by severity and check. Lint only reads, so
// this tab only reads too: each finding opens its note in the drawer, or in Obsidian through the app's own link,
// and the fix is Mohamed's, in Obsidian. Everything shown is text (textContent).
import { card, sentences, viewSource } from "./fold.js";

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
  let groups = [];

  function render() {
    // Commit 16c: grouped by note; each group's line and each finding's sentence are the server's.
    els.list.replaceChildren();
    let shownAny = false;
    for (const g of groups) {
      const shown = filterFindings(g.findings, els.severity.value, els.check.value);
      if (!shown.length) continue;
      shownAny = true;
      const c = card(document, { title: g.line, summary: g.where, pills: [g.worst], cls: `lint-${g.worst}`,
        ref: { kind: "lint", id: g.where } }, (body) => {
        body.append(sentences(document, shown.map((f) => f.sentence)));
        const links = el("div", "panel-buttons");
        if (g.ref) {
          const open = el("button", "small", "open");
          open.type = "button";
          open.addEventListener("click", () => openNote(g.ref));
          links.appendChild(open);
        }
        if (g.obsidian && g.obsidian.startsWith("obsidian://open?path=")) { // ★ the app's own link, by path
          const obs = el("button", "small", "Obsidian");
          obs.type = "button";
          obs.addEventListener("click", () => { window.location.href = g.obsidian; });
          links.appendChild(obs);
        }
        body.append(links, viewSource(document, JSON.stringify(shown, null, 2)));
      });
      els.list.appendChild(c.box);
    }
    if (!shownAny) els.list.appendChild(el("p", "muted", findings.length ? "nothing matches the filter" : "no findings"));
  }

  async function load() {
    els.summary.textContent = "linting…";
    const r = await api(`/api/lint?all=${els.all.checked ? 1 : 0}`);
    findings = r.findings;
    groups = r.groups;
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
