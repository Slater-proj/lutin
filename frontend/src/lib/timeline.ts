// What happened on this machine, in lanes (GET /timeline, 3.0 C.5): where a block goes, on which row, and the marks of the axis. Pure functions, tested in
// timeline.test.ts; the screen is components/Timeline.svelte.

export const LANES = ["answers", "agents", "automations", "changes", "outside"] as const;
export type LaneId = (typeof LANES)[number];
export type BlockState = "done" | "failed" | "stopped" | "running" | "waiting";

export type Block = {
  start: number; // seconds
  end: number;
  state: BlockState;
  title: string;
  conversation: string;
  count?: number;
  model?: string;
  tokens?: number;
  targets?: string[];
  more_targets?: number;
  place?: string;
  cost?: number;
  send?: string;
};
export type Lane = { id: LaneId; blocks: Block[]; more: number; begins?: number | null };
export type TimelineView = { from: number; to: number; lanes: Lane[] };

export const RANGES = [1, 6, 24, 168] as const;
export type Range = (typeof RANGES)[number];

/** What names each block of a lane from one reading to the next: not its place, which moves as the oldest ones leave. */
function keysOf(lane: Lane): string[] {
  const seen = new Map<string, number>();
  return lane.blocks.map((block) => {
    const key = [lane.id, block.start, block.send || block.conversation].join(":");
    const again = seen.get(key) ?? 0;
    seen.set(key, again + 1);
    return again ? key + ":" + again : key;
  });
}

export type Placed = { block: Block; key: string; left: number; width: number; row: number };

/** The least width of a block, in percent of the lane: a moment is still something one can point at. */
export const LEAST = 0.7;
export const ROWS = 4;

/** Where each block goes, in percent; two that overlap are on two rows, at most ROWS (then they share the row that is free the soonest). */
export function placed(lane: Lane, from: number, to: number): Placed[] {
  const span = Math.max(1, to - from);
  const ends: number[] = [];
  const keys = keysOf(lane);
  return lane.blocks.map((block, index) => {
    const start = Math.max(from, block.start);
    const width = Math.min(100, Math.max(LEAST, ((Math.min(to, block.end) - start) / span) * 100));
    const left = Math.min(100 - width, Math.max(0, ((start - from) / span) * 100));
    let row = ends.findIndex((end) => end <= left);
    if (row < 0) row = ends.length < ROWS ? ends.length : ends.indexOf(Math.min(...ends));
    ends[row] = left + width + 0.15;
    return { block, key: keys[index], left, width, row };
  });
}

export const rowsOf = (list: Placed[]): number => list.reduce((most, one) => Math.max(most, one.row + 1), 1);

const EVERY: Record<Range, number> = { 1: 600, 6: 3600, 24: 3 * 3600, 168: 24 * 3600 }; // seconds between two marks

/** The marks of the axis, on round hours of the clock of the person (midnight for a week), never on the edges. */
export function marks(from: number, to: number, range: Range, offset = (at: number): number => -new Date(at * 1000).getTimezoneOffset() * 60): { at: number; left: number }[] {
  const every = EVERY[range];
  const out: { at: number; left: number }[] = [];
  let last = -Infinity;
  // step by step on the clock, not in seconds: the day the clock changes has 23 or 25 hours
  for (let clock = Math.ceil((from + offset(from)) / every) * every; ; clock += every) {
    const at = clock - offset(clock - offset(from));
    if (at >= to) break;
    if (at <= last) continue; // the hour the clock skipped
    last = at;
    const left = ((at - from) / (to - from)) * 100;
    if (left > 2 && left < 97) out.push({ at, left });
  }
  return out;
}

/** A mark in words: the hour, or the day for a week. */
export function markLabel(at: number, range: Range, lang: "en" | "fr"): string {
  const date = new Date(at * 1000);
  return range === 168
    ? date.toLocaleDateString(lang === "fr" ? "fr-FR" : "en-GB", { weekday: "short", day: "numeric" })
    : date.toLocaleTimeString(lang === "fr" ? "fr-FR" : "en-GB", { hour: "2-digit", minute: "2-digit" });
}

/** How long, in the two largest units: « 2 h 05 », « 3 min », « 12 s ». */
export function lasted(seconds: number): string {
  const whole = Math.max(0, Math.round(seconds));
  if (whole < 60) return whole + " s";
  const minutes = Math.round(whole / 60);
  if (minutes < 60) return minutes + " min";
  return Math.floor(minutes / 60) + " h " + String(minutes % 60).padStart(2, "0");
}

export type Line = { lane: LaneId; key: string; block: Block };

/** Every block in one list, the latest first: the same thing for who reads rather than looks. */
export function inOrder(view: TimelineView): Line[] {
  return view.lanes
    .flatMap((lane) => {
      const keys = keysOf(lane);
      return lane.blocks.map((block, index) => ({ lane: lane.id, key: keys[index], block }));
    })
    .sort((a, b) => b.block.start - a.block.start || a.key.localeCompare(b.key));
}
