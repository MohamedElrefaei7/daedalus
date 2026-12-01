// Slash-command completion from the command layer's registry (the list arrives in the server's hello).
export function matches(text, commands) {
  if (!text.startsWith("/") || /\s/.test(text)) return [];
  return commands.filter((c) => c.startsWith(text));
}

export function commonPrefix(words) {
  if (!words.length) return "";
  let prefix = words[0];
  for (const w of words.slice(1)) {
    let i = 0;
    while (i < prefix.length && i < w.length && prefix[i] === w[i]) i++;
    prefix = prefix.slice(0, i);
  }
  return prefix;
}

// What Tab does to the line: one match completes it (with a space); several extend it to their common prefix.
export function complete(text, commands) {
  const found = matches(text, commands);
  if (found.length === 1) return found[0] + " ";
  if (found.length > 1) {
    const prefix = commonPrefix(found);
    return prefix.length > text.length ? prefix : text;
  }
  return text;
}
