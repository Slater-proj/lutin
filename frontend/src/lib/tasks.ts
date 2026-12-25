// The scheduled tasks as the Agents screen says them. Pure functions (tested in tasks.test.ts).
import { formatMoment } from "./format";
import { language } from "./messages";

export type RunState = "never" | "running" | "ok" | "failed" | "stopped" | "interrupted" | "missed" | "retrying";

export interface ScheduledTask {
  id: string;
  name: string;
  request: string;
  time: string;
  days: number[];
  date: string;
  notify: string;
  trigger: "weekly" | "cron" | "interval"; // weekly: time and days (or a date); the others have neither
  cron: string;
  interval_minutes: number;
  missed: "skip" | "once";
  retries: number;
  retry_at: string;
  recipe: { name: string; version: number; autonomous: boolean } | null; // a recipe task starts its mission at each moment
  mission: string;
  project: string; // the work folder it runs in ("" for the current one)
  active: boolean;
  next_run: string;
  running: boolean;
  last_run_at: string;
  last_state: RunState;
  last_error: string;
  conversation: string;
  history: { at: string; state: RunState; seconds: number; error: string }[];
}

/** Monday is 0, as the server says it. The names come from the browser, in the language of the page. */
export function dayName(day: number, lang: string): string {
  return new Date(2024, 0, 1 + day).toLocaleDateString(lang, { weekday: "short" });
}

/** « Mon, Tue, Wed » ; « every day » when all seven are chosen is left to the caller (it has the word in its language). */
export function dayList(days: number[], lang: string): string {
  return [...days].sort((a, b) => a - b).map((day) => dayName(day, lang)).join(", ");
}

export function isEveryDay(days: number[]): boolean {
  return new Set(days).size === 7;
}

/** The days a form sends: the checked ones, in order, without doubles. */
export function chosenDays(checked: boolean[]): number[] {
  return checked.flatMap((on, day) => (on ? [day] : []));
}

/** The moment of a run, written like every other moment: « 31 déc., 07:00 ». */
export function shownMoment(iso: string, lang: "en" | "fr" = language(), today: Date = new Date()): string {
  return iso && formatMoment(iso, lang, today);
}
