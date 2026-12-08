// What the charts of the Health screen need before they draw: scales, paths, shares and tallies. Pure functions (tested in charts.test.ts):
// the components only put the numbers on the page, in plain SVG, and say the same thing in words.

/** A straight scale from a domain to a range. A domain of a single point puts everything in the middle of the range. */
export function linear(domain: readonly [number, number], range: readonly [number, number]): (value: number) => number {
  const [from, to] = domain;
  const [start, end] = range;
  if (from === to) return () => (start + end) / 2;
  return (value) => start + ((value - from) / (to - from)) * (end - start);
}

const finite = (value: unknown): value is number => typeof value === "number" && Number.isFinite(value);
const round = (value: number): number => Math.round(value * 100) / 100;

export interface Summary {
  min: number;
  max: number;
  mean: number;
  last: number;
  count: number;
}

/** The extremes, the mean and the last value of the measures that are numbers; null when there is none. */
export function summary(values: readonly (number | null | undefined)[]): Summary | null {
  const numbers = values.filter(finite);
  if (!numbers.length) return null;
  return {
    min: Math.min(...numbers),
    max: Math.max(...numbers),
    mean: numbers.reduce((sum, value) => sum + value, 0) / numbers.length,
    last: numbers[numbers.length - 1],
    count: numbers.length,
  };
}

export interface SparkPoint {
  x: number;
  y: number;
  value: number;
}

export interface Spark {
  points: SparkPoint[];
  /** The path of the line (« M2,18L98,2 »). */
  line: string;
  /** The same path closed down to the floor of the drawing, for the soft area under the line. */
  area: string;
}

/** A small line chart of a series in `width` x `height`, `pad` from every edge. The first measure sits at the left edge and the last at the right
 *  one; a missing measure leaves a gap in time, not a shift. The largest value is at the top. A flat series runs through the middle. Null when
 *  nothing was measured. */
export function sparkline(values: readonly (number | null | undefined)[], width: number, height: number, pad: number): Spark | null {
  const stats = summary(values);
  if (!stats) return null;
  const across = linear([0, Math.max(1, values.length - 1)], [pad, width - pad]);
  const up = linear([stats.min, stats.max], [height - pad, pad]);
  const points: SparkPoint[] = [];
  values.forEach((value, index) => {
    if (!finite(value)) return;
    points.push({ x: values.length === 1 ? width / 2 : round(across(index)), y: round(up(value)), value });
  });
  const line = points.map((point, index) => `${index ? "L" : "M"}${point.x},${point.y}`).join("");
  const floor = round(height - pad);
  const last = points[points.length - 1];
  return { points, line, area: `${line}L${last.x},${floor}L${points[0].x},${floor}Z` };
}

/** How full a gauge is: the share used (0 to 1) and the percentage to say. A gauge that is not quite full never says 100 %, one that is not
 *  empty never says 0 %. Null without a total or without a measure. */
export function gaugeShare(used: number | null | undefined, total: number | null | undefined): { share: number; percent: number } | null {
  if (!finite(used) || !finite(total) || total <= 0) return null;
  const share = Math.max(0, Math.min(1, used / total));
  let percent = Math.round(share * 100);
  if (share > 0 && share < 1) percent = Math.max(1, Math.min(99, percent));
  return { share, percent };
}

export interface Segment {
  key: string;
  count: number;
  /** Where it starts and how wide it is, as shares of the whole (0 to 1). */
  start: number;
  share: number;
  /** The percentage to say; the percentages of all the segments add up to 100. */
  percent: number;
}

const OUTCOME_ORDER = ["completed", "failed", "stopped", "unfinished"];

/** Counts as side-by-side segments: the keys of `order` first in that order (a key keeps its place whatever the others are), then any other
 *  alphabetically. The turns by outcome by default. What did not happen is left out. */
export function outcomeSegments(counts: Record<string, number>, order: readonly string[] = OUTCOME_ORDER): Segment[] {
  const keys = Object.keys(counts)
    .filter((key) => finite(counts[key]) && counts[key] > 0)
    .sort((a, b) => {
      const first = order.indexOf(a);
      const second = order.indexOf(b);
      return (first < 0 ? order.length : first) - (second < 0 ? order.length : second) || a.localeCompare(b);
    });
  const total = keys.reduce((sum, key) => sum + counts[key], 0);
  if (!total) return [];
  // Percentages that add up to 100: the floor of each, then the remaining points go to the largest remainders.
  const exact = keys.map((key) => (counts[key] / total) * 100);
  const percents = exact.map(Math.floor);
  let left = 100 - percents.reduce((sum, value) => sum + value, 0);
  [...exact.keys()]
    .sort((a, b) => exact[b] - Math.floor(exact[b]) - (exact[a] - Math.floor(exact[a])) || a - b)
    .forEach((index) => {
      if (left > 0) {
        percents[index] += 1;
        left -= 1;
      }
    });
  let start = 0;
  return keys.map((key, index) => {
    const share = counts[key] / total;
    const segment = { key, count: counts[key], start, share, percent: percents[index] };
    start += share;
    return segment;
  });
}

/** A number with one decimal, in the decimal mark of the language (« 38,5 » / « 38.5 »). */
export function decimal(value: number, lang: "en" | "fr"): string {
  const text = value.toFixed(1);
  return lang === "fr" ? text.replace(".", ",") : text;
}

export type Tone = "ok" | "info" | "warning" | "critical";

/** The order tones are listed in on the overview: from fine to worst. */
export const TONE_ORDER: readonly Tone[] = ["ok", "info", "warning", "critical"];

/** The lines of the health counted by level. A level this version does not know counts as a warning, never as fine. */
export function itemTally(items: readonly { level: string }[]): { ok: number; warning: number; critical: number } {
  const tally = { ok: 0, warning: 0, critical: 0 };
  for (const item of items) {
    if (item.level === "ok") tally.ok += 1;
    else if (item.level === "critical") tally.critical += 1;
    else tally.warning += 1;
  }
  return tally;
}

/** What a check of the self-test is: the kind the server gives (`ok`, `info`, `failed`), else its `ok`. A kind this version does not know is a
 *  warning: it is shown, never taken for a success. */
export function checkTone(check: { kind?: string; ok: boolean }): Tone {
  if (check.kind === undefined) return check.ok ? "ok" : "critical";
  if (check.kind === "ok") return "ok";
  if (check.kind === "info") return "info";
  if (check.kind === "failed") return "critical";
  return "warning";
}

/** The sentence above the self-test: « all works » only when every check passed. The overall `ok` of the server counts the important
 *  checks only, and rc1 said « Tout marche. » above a failed web search. */
export function selfTestVerdict(result: { ok: boolean; checks: readonly { kind?: string; ok: boolean }[] }): { key: "all" | "mostly" | "bad"; failed: number } {
  const failed = result.checks.filter((check) => checkTone(check) === "critical").length;
  if (!result.ok) return { key: "bad", failed };
  return failed ? { key: "mostly", failed } : { key: "all", failed: 0 };
}
