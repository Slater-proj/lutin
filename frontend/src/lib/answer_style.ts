// The style of the answers of one conversation (src/lutin/answer_style.py): an instruction, a model, how long it thinks, how it picks its words. Pure
// functions, tested in answer_style.test.ts.
import type { MessageKey } from "./messages";

export type Effort = "low" | "medium" | "high";
export const EFFORTS: Effort[] = ["low", "medium", "high"];

export interface Sampling {
  temperature?: number;
  top_p?: number;
  top_k?: number;
  min_p?: number;
  repeat_penalty?: number;
  presence_penalty?: number;
  frequency_penalty?: number;
  dry_multiplier?: number;
  xtc_probability?: number;
  seed?: number;
  stop?: string[];
}

export interface AnswerStyle {
  name?: string;
  instruction?: string;
  model?: string;
  effort?: Effort;
  sampling?: Sampling;
}

/** The numbers one can set, in the order shown: the bounds are those of the server; the first is what most people change. */
export const NUMBERS: { name: Exclude<keyof Sampling, "stop">; min: number; max: number; step: number; llamaOnly?: boolean }[] = [
  { name: "temperature", min: 0, max: 2, step: 0.1 },
  { name: "top_p", min: 0, max: 1, step: 0.05 },
  { name: "top_k", min: 0, max: 200, step: 1 },
  { name: "min_p", min: 0, max: 1, step: 0.01 },
  { name: "repeat_penalty", min: 0.8, max: 2, step: 0.05 },
  { name: "presence_penalty", min: -2, max: 2, step: 0.1 },
  { name: "frequency_penalty", min: -2, max: 2, step: 0.1 },
  { name: "dry_multiplier", min: 0, max: 2, step: 0.1, llamaOnly: true },
  { name: "xtc_probability", min: 0, max: 1, step: 0.05, llamaOnly: true },
  { name: "seed", min: 0, max: 2147483647, step: 1 },
];
export const STOPS_MAX = 4;

/** The styles offered to start with: their name and instruction are in the language of the page. */
export const STARTERS: { id: string; sampling?: Sampling; effort?: Effort }[] = [
  { id: "short" },
  { id: "steps" },
  { id: "careful", sampling: { temperature: 0.2 }, effort: "high" },
  { id: "creative", sampling: { temperature: 1.1, min_p: 0.05 } },
  { id: "critic", effort: "high" },
];

export function starters(t: (key: MessageKey) => string): AnswerStyle[] {
  return STARTERS.map(({ id, ...rest }) => ({ name: t(("style.start." + id) as MessageKey), instruction: t(("style.start_text." + id) as MessageKey), ...rest }));
}

/** Without what is empty: {} is « no style ». */
export function tidy(style: AnswerStyle): AnswerStyle {
  const sampling = Object.fromEntries(Object.entries(style.sampling ?? {}).filter(([, value]) => (Array.isArray(value) ? value.length : value !== undefined && value !== null)));
  const kept: AnswerStyle = {
    ...(style.instruction?.trim() ? { instruction: style.instruction.trim() } : {}),
    ...(style.model ? { model: style.model } : {}),
    ...(style.effort ? { effort: style.effort } : {}),
    ...(Object.keys(sampling).length ? { sampling } : {}),
  };
  return Object.keys(kept).length && style.name ? { name: style.name, ...kept } : kept;
}

const written = (value: unknown): string =>
  value && typeof value === "object" && !Array.isArray(value)
    ? "{" + Object.entries(value).sort(([a], [b]) => (a < b ? -1 : 1)).map(([key, inside]) => key + ":" + written(inside)).join() + "}"
    : JSON.stringify(value);

/** The same answers, whatever the order the server gives the fields in. */
export const same = (one: AnswerStyle, other: AnswerStyle): boolean => written(tidy(one)) === written(tidy(other));

/** The style with this change. A style changed by hand is no longer the one of that name: it loses it until it is kept again. */
export function changed(style: AnswerStyle, patch: Partial<AnswerStyle>): AnswerStyle {
  const next = tidy({ ...style, ...patch });
  delete next.name;
  return next;
}

/** What a field holds, within its bounds: undefined when it is empty (automatic) or not a number. */
export function numberIn(text: string, { min, max, step }: { min: number; max: number; step: number }): number | undefined {
  const value = Number(text.trim().replace(",", "."));
  if (!text.trim() || !Number.isFinite(value)) return undefined;
  const within = Math.min(max, Math.max(min, value));
  return Number.isInteger(step) ? Math.round(within) : Math.round(within * 1000) / 1000;
}

/** « one per line » → the texts that end an answer. */
export const stops = (text: string): string[] => text.split("\n").map((line) => line.trim().slice(0, 40)).filter(Boolean).slice(0, STOPS_MAX);
