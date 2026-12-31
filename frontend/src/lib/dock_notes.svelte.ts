// What the person closed over the field: a note stays closed in its conversation until it has something new to say (`stamp`: what it said). Kept by the
// browser, so that a reload does not bring everything back.
const KEY = "lutin-dock-closed";
const MOST = 80; // notes remembered

function read(): Record<string, string> {
  try {
    const found: unknown = JSON.parse(localStorage.getItem(KEY) ?? "{}");
    return found && typeof found === "object" && !Array.isArray(found) ? (found as Record<string, string>) : {};
  } catch {
    return {}; // storage blocked or unreadable: nothing was closed
  }
}

let closed = $state.raw<Record<string, string>>(read());

/** A short mark of a text: enough to tell what was said from what is said now. */
export function markOf(text: string): string {
  let sum = 0;
  for (let at = 0; at < text.length; at += 1) sum = (sum * 31 + text.charCodeAt(at)) | 0;
  return `${text.length}-${(sum >>> 0).toString(36)}`;
}

export function isClosed(conversation: string, note: string, said: string): boolean {
  return closed[`${conversation}/${note}`] === markOf(said);
}

export function closeNote(conversation: string, note: string, said: string): void {
  const name = `${conversation}/${note}`;
  const others = Object.entries(closed).filter(([key]) => key !== name);
  closed = Object.fromEntries([...others, [name, markOf(said)] as const].slice(-MOST));
  try {
    localStorage.setItem(KEY, JSON.stringify(closed));
  } catch {
    // closed as long as the page
  }
}
