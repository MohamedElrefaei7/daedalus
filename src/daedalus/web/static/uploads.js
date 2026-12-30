// Adding files (commits 14b and 21c): dropped anywhere on the workspace, or picked with the button beside the message
// box. Each goes to /api/upload by itself, one after the other, and the server streams it, checks it and runs /add on it.
// ★ Nothing is checked here that the server doesn't check too, and a tab that can't act sends nothing.
export const hasFiles = (e) => [...(e.dataTransfer?.types || [])].includes("Files");

// send(file, progress): the request, as {ok, error}. say(text): a line in Activity; it returns a function that changes it.
// can(): {live, actions}. ready(): the orchestrator's window is open, so what happened has somewhere to show.
export function createUploads({ doc, hint, button, input, can, ready, say, send }) {
  let depth = 0;
  let queue = Promise.resolve(); // one at a time, each with its own result

  async function one(file) {
    const c = can();
    if (!c.actions) {
      say(`${file.name} wasn't sent: ${c.live ? "wait until what's running has finished" : "this tab doesn't have the session"}.`);
      return;
    }
    const change = say(`Adding ${file.name}…`);
    const got = await send(file, (share) => change(`Adding ${file.name}… ${Math.round(100 * share)}%`)).catch((e) => ({ ok: false, error: String(e.message || e) }));
    change(got.ok ? `Sent ${file.name}` : `${file.name} wasn't added: ${got.error}`);
  }
  function add(files) {
    const list = [...files];
    if (!list.length) return queue;
    queue = queue.then(async () => {
      await ready();
      for (const f of list) await one(f);
    });
    return queue;
  }

  const over = (on) => { hint.hidden = !on; };
  doc.addEventListener("dragenter", (e) => {
    if (!hasFiles(e)) return;
    e.preventDefault();
    depth += 1;
    over(can().actions);
  });
  doc.addEventListener("dragover", (e) => { if (hasFiles(e)) e.preventDefault(); });
  doc.addEventListener("dragleave", (e) => {
    if (!hasFiles(e)) return;
    depth = Math.max(0, depth - 1);
    if (!depth) over(false);
  });
  doc.addEventListener("drop", (e) => {
    if (!hasFiles(e)) return;
    e.preventDefault(); // ★ or the browser would open the file in place of the page
    depth = 0;
    over(false);
    add(e.dataTransfer.files);
  });
  button.addEventListener("click", () => input.click());
  input.addEventListener("change", () => {
    const files = [...input.files];
    input.value = ""; // so the same file can be picked again
    add(files);
  });
  return { add, setEnabled(on) { button.disabled = !on; } };
}

// The request itself: the token, one file, and how far it is.
export function postFile(makeRequest, makeForm, token, project = () => null) {
  return (file, progress) => new Promise((resolve) => {
    const xhr = makeRequest();
    xhr.open("POST", "/api/upload");
    xhr.setRequestHeader("Authorization", `Bearer ${token()}`);
    if (project()) xhr.setRequestHeader("x-daedalus-project", encodeURIComponent(project())); // the one he sees
    xhr.upload.addEventListener("progress", (e) => { if (e.lengthComputable) progress(e.loaded / e.total); });
    xhr.addEventListener("load", () => {
      let body = {};
      try { body = JSON.parse(xhr.responseText); } catch { /* not JSON */ }
      resolve({ ok: xhr.status === 200, error: body.error || `the server said ${xhr.status}` });
    });
    xhr.addEventListener("error", () => resolve({ ok: false, error: "the upload failed" }));
    const form = makeForm();
    form.append("file", file, file.name);
    xhr.send(form);
  });
}
