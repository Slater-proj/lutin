// The files of a request the person looked at and keeps: a mark for reading, per browser. The file is already in the folder and can still be put back.
const KEY = "lutin-kept-changes";
const MOST = 40; // requests remembered

function read(): Record<string, string[]> {
  try {
    const found: unknown = JSON.parse(localStorage.getItem(KEY) ?? "{}");
    return found && typeof found === "object" && !Array.isArray(found) ? (found as Record<string, string[]>) : {};
  } catch {
    return {}; // storage blocked or unreadable: nothing is marked
  }
}

const name = (conversation: string, turn: string | null): string => `${conversation}/${turn ?? ""}`;

export function keptFiles(conversation: string, turn: string | null): string[] {
  const kept = read()[name(conversation, turn)];
  return Array.isArray(kept) ? kept.filter((path) => typeof path === "string") : [];
}

export function keepFiles(conversation: string, turn: string | null, paths: string[]): void {
  const others = Object.entries(read()).filter(([key]) => key !== name(conversation, turn));
  const entries = paths.length ? [...others, [name(conversation, turn), paths]] : others;
  try {
    localStorage.setItem(KEY, JSON.stringify(Object.fromEntries(entries.slice(-MOST))));
  } catch {
    // the mark lasts as long as the page
  }
}
