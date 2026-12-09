// A tool call in the chat (commit 16e): one collapsed line, the server's sentence (app/describe.py) and its mark:
// ✓ the call ran, ✗ the call itself failed, • it ran and what it found is bad news (lint findings, a failing
// check). The raw arguments and result sit behind the line's chevron, collapsed until Mohamed opens them.
// ★ Everything here is text: the arguments and the result come from DeepSeek, notes and runs, so they're set with
// textContent and never parsed as HTML.

export const MARKS = { "✓": "ran", "✗": "failed", "•": "bad-news" };

export function toolLine(doc, m) {
  const el = (tag, cls, text) => {
    const e = doc.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  };
  const mark = m.mark || (m.ok ? "✓" : "✗");
  const box = el("div", `tool-line ${MARKS[mark] || "ran"}`);
  const head = el("div", "tool-head");
  const chev = el("button", "chev", "▸");
  chev.type = "button";
  chev.setAttribute("aria-expanded", "false");
  chev.title = "the call's arguments and result";
  head.append(chev, el("span", "tool-mark", mark), el("span", "tool-text", m.text || m.label));
  box.append(head);
  if (m.detail && mark === "✗") box.append(el("div", "tool-detail", m.detail));
  const raw = el("div", "tool-raw");
  raw.hidden = true; // ★ collapsed by default
  raw.append(el("div", "tool-raw-label", "arguments"), el("pre", "mono", m.args || "{}"),
    el("div", "tool-raw-label", "result"), el("pre", "mono", m.result || ""));
  box.append(raw);
  chev.addEventListener("click", () => {
    raw.hidden = !raw.hidden;
    chev.textContent = raw.hidden ? "▸" : "▾";
    chev.setAttribute("aria-expanded", String(!raw.hidden));
  });
  return { box, chev, raw };
}
