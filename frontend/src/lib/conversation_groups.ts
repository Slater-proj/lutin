// The list of conversations put in order (3.0): the pinned ones, then by when they were last active, of every project or of the one in use.
// Pure functions, tested in conversation_groups.test.ts.
import { formatDay } from "./format";
import type { ConversationSummary } from "./types";

export type Period = "pinned" | "today" | "yesterday" | "week" | "older";
export type Scope = "all" | "project";

const DAY = 86_400_000;

/** The date a conversation was last active: the server writes « 2026-12-23T14:20:00.123 », older data « 2026-12-23 14:20 ». Null when it cannot be read. */
export function activeAt(entry: Pick<ConversationSummary, "updated_at">): Date | null {
  const read = new Date(entry.updated_at.replace(" ", "T"));
  return Number.isNaN(read.getTime()) ? null : read;
}

function periodOf(entry: ConversationSummary, now: Date): Period {
  if (entry.pinned) return "pinned";
  const at = activeAt(entry);
  if (!at) return "older";
  // by calendar day, at noon: an hour gained or lost in the season never moves a conversation to another day
  const noon = (date: Date): number => new Date(date.getFullYear(), date.getMonth(), date.getDate(), 12).getTime();
  const days = Math.round((noon(now) - noon(at)) / DAY);
  return days <= 0 ? "today" : days === 1 ? "yesterday" : days < 7 ? "week" : "older";
}

/** The groups that hold something, in order; inside, the order the server gave (the most recent first). */
export function groupsOf<T extends ConversationSummary>(entries: T[], now: Date): { period: Period; entries: T[] }[] {
  const order: Period[] = ["pinned", "today", "yesterday", "week", "older"];
  return order.map((period) => ({ period, entries: entries.filter((entry) => periodOf(entry, now) === period) })).filter((group) => group.entries.length);
}

/** When, in as few letters as possible: the time today, else the day. */
export function whenOf(entry: ConversationSummary, lang: "en" | "fr", now: Date): string {
  const at = activeAt(entry);
  if (!at) return "";
  return at.toDateString() === now.toDateString() ? at.toLocaleTimeString(lang === "fr" ? "fr-FR" : "en-GB", { hour: "2-digit", minute: "2-digit" }) : formatDay(entry.updated_at, lang, now);
}

/** The conversations of the project in use, with those that have none yet: a new one goes there at its first answer. */
export function inScope<T extends ConversationSummary>(entries: T[], scope: Scope, project: string): T[] {
  return scope === "all" || !project ? entries : entries.filter((entry) => !entry.project || entry.project === project);
}

const KEPT = "lutin.chat.scope";

export function readScope(): Scope {
  try {
    return localStorage.getItem(KEPT) === "project" ? "project" : "all";
  } catch {
    return "all";
  }
}

export function keepScope(scope: Scope): void {
  try {
    localStorage.setItem(KEPT, scope);
  } catch {
    /* a browser that keeps nothing: the choice lasts as long as the page */
  }
}
