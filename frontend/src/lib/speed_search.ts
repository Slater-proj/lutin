// « Optimise (5 min) » as the server tells it (`/engines/llamacpp/sweep`, lutin.llamacpp_sweep): the trials, what is proposed and what is in use.
// Pure functions (tested in speed_search.test.ts).
import { t } from "./messages";

export interface Figures {
  writing: number | null; // tokens per second
  reading: number | null; // tokens per second, a long text never read before
}

export interface Options {
  batch: number | null; // tokens read at once; null: the usual 512
  guess_ahead: boolean;
  cpu_share?: number | null; // of the experts the card does not hold, the share the processor computes itself
  draft?: string; // the helper model that guesses the next words, "" for none
}

export type Trial = Options & Figures & { error: string; kept: boolean; least_free: { ram: number | null; vram: number | null } };
export type Change = Options & { before: Figures; after: Figures };

export interface Search {
  state: "idle" | "running" | "done" | "stopped" | "failed";
  model: string;
  seconds: number;
  budget_s: number;
  trials: Trial[];
  best: Change | null;
  advice: string;
  kept: Record<string, Change & { date: string; in_use: boolean }>;
}

/** The options in words. */
export function optionsName(options: Options): string {
  const said = [...(options.batch ? [t("search.batch", options.batch)] : []), ...(options.cpu_share ? [t("search.share", Math.round(options.cpu_share * 100))] : []), ...(options.guess_ahead ? [t("search.ahead")] : []), ...(options.draft ? [t("search.draft", options.draft)] : [])];
  const name = said.join(" + ") || t("search.usual");
  return name[0].toUpperCase() + name.slice(1);
}

/** How long each bar is, 0 to 1, against the best figure of its kind in this search. */
export function bars(trials: Trial[]): { reading: number; writing: number }[] {
  const top = (kind: "reading" | "writing"): number => Math.max(1, ...trials.map((one) => one[kind] ?? 0));
  const [reading, writing] = [top("reading"), top("writing")];
  return trials.map((one) => ({ reading: (one.reading ?? 0) / reading, writing: (one.writing ?? 0) / writing }));
}

/** The part of the time spent, never full while it runs: the last trial may end after the five minutes. */
export function progress(search: Search): number {
  return Math.min(0.97, Math.max(0.03, search.seconds / Math.max(1, search.budget_s)));
}
