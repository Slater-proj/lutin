// The undoable requests of a conversation (ADR 0030): how one is named in the chooser of the changes card.

export type Turn = { id: string; at: number; files: number; commands: string[] };

// « 14:32 » for a request of today, « 3 Dec, 14:32 » for an older one; "" when the time is unknown (0).
export function turnTime(at: number, now: Date, lang: "en" | "fr"): string {
  if (!at) return "";
  const when = new Date(at * 1000);
  const clock = when.toLocaleTimeString(lang, { hour: "2-digit", minute: "2-digit" });
  if (when.toDateString() === now.toDateString()) return clock;
  return `${when.toLocaleDateString(lang, { day: "numeric", month: "short" })}, ${clock}`;
}

// The position of a request in the list sent by the server (newest first): 0 is the last request.
export function isLatest(turns: Turn[], id: string | null): boolean {
  return !turns.length || id === null || turns[0].id === id;
}
