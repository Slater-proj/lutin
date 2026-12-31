// A deep research as the page knows it (ADR 0063, src/lutin/research.py): its state, how far it is, and the pages its report cites. Pure functions,
// tested in research.test.ts.
import type { WebSource } from "./web_sources";

export type ResearchState = "planning" | "plan" | "searching" | "writing" | "checking" | "done" | "paused" | "stopped" | "failed";
export type Depth = "quick" | "normal" | "full";
export interface ResearchPart {
  question: string;
  query: string;
  searches: string[];
  read: boolean;
  /** Its part of the report exists (the light view), or the text itself (the whole one). */
  written?: boolean;
  text?: string;
  checked: boolean;
  checks: { claim: string; sources: number[]; verdict: "supported" | "to_check"; sites: number }[];
}
export interface ResearchPage {
  n: number;
  part: number;
  url: string;
  title: string;
  site: string;
  date: string;
  /** Its number in the report, 0 when the report does not cite it. */
  cited?: number;
  text?: string;
}
export interface Research {
  id: string;
  conversation: string;
  question: string;
  title: string;
  depth: Depth;
  limits: { parts: number; pages: number; minutes: number };
  state: ResearchState;
  why: string;
  error: string;
  parts: ResearchPart[];
  pages: ResearchPage[];
  now: string;
  preview: string;
  creation: string;
  seconds: number;
}

export const DEPTHS: Record<Depth, { pages: number; minutes: number }> = { quick: { pages: 10, minutes: 10 }, normal: { pages: 25, minutes: 30 }, full: { pages: 60, minutes: 90 } };
export const STEPS = ["read", "write", "check"] as const;

/** Whether the machine works on it now. */
export const running = (state: ResearchState): boolean => state === "planning" || state === "searching" || state === "writing" || state === "checking";

/** The step under way (0 read, 1 write, 2 check), from what exists rather than from the state: a pause keeps its place. */
export function stepOf(research: Research): number {
  if (research.parts.some((part) => !part.read)) return 0;
  if (research.parts.some((part) => part.written) && research.state !== "writing") return 2;
  return research.parts.every((part) => part.checked || !part.written) && research.parts.some((part) => part.checked) ? 2 : 1;
}

/** How far it is, 0 to 1. Reading counts for half; it moves with each page, and never goes back. */
export function progress(research: Research): number {
  const count = research.parts.length;
  if (!count) return 0;
  if (research.state === "done") return 1;
  const read = research.parts.filter((part) => part.read).length;
  const goal = Math.max(1, Math.ceil(research.limits.pages / count));
  const here = research.pages.filter((page) => page.part === read).length;
  const reading = Math.min(1, (read + (read < count ? Math.min(0.9, here / goal) : 0)) / count);
  const written = research.parts.filter((part) => part.written).length / count;
  const checked = research.parts.filter((part) => part.checked).length / count;
  return Math.min(0.98, 0.5 * reading + 0.3 * written + 0.18 * checked);
}

/** « 4 min 05 s »: how long it has worked. */
export function duration(seconds: number): string {
  const whole = Math.max(0, Math.round(seconds));
  const minutes = Math.floor(whole / 60);
  return minutes ? `${minutes} min ${String(whole % 60).padStart(2, "0")} s` : `${whole} s`;
}

/** The sites read, the last first, each once, with how many pages. */
export function sites(pages: ResearchPage[]): { site: string; count: number }[] {
  const all = new Map<string, number>();
  for (const page of pages) all.set(page.site, (all.get(page.site) ?? 0) + 1);
  return [...all].map(([site, count]) => ({ site, count })).reverse();
}

/** The pages by the number the report gives them, as the citations of an answer read them. */
export function citedPages(research: Research): Map<number, WebSource> {
  return new Map(
    research.pages
      .filter((page) => page.cited)
      .map((page) => [page.cited!, { n: page.cited!, url: page.url, title: page.title, passages: (page.text ?? "").split(" […] ").filter(Boolean), summary: page.date ? [page.date] : [] }]),
  );
}
