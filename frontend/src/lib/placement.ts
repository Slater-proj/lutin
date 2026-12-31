// Where a model goes on this machine and how fast it answers, as the server plans it (lutin.placement, ADR 0056). The page draws the plan; it never
// works one out. Pure functions (tested in placement.test.ts).

export type Level = "great" | "good" | "tight" | "blocked";
export type Place = "vram" | "ram" | "disk";
export type Part = "overhead" | "dense" | "conversation" | "vision" | "draft" | "experts" | "lazy" | "file";
export type Speed = readonly [number, number]; // tokens per second, at worst and at best

/** What a line of a list knows of the plan (`fit.placement`), in bytes. */
export interface Compact {
  level: Level;
  vram: number;
  ram: number;
  disk: number;
  speed: Speed | null;
  context: number;
  whole: boolean;
  insist: boolean;
  disk_short?: { size: number; free: number } | null; // the disk has no room for it today: a warning, never a reason to hide it
  measured?: number | null; // tokens per second measured here with this engine
}

/** What this machine really gave with this model: a short answer, already loaded. */
export interface Measured {
  speed: number;
  first_token_s: number | null;
  reading?: { tokens: number; seconds: number } | null; // the wait before the first word of a long conversation
  when: string;
  redo?: string; // the card, its driver or the engine changed since: one sentence, "" when nothing did
  slower?: string; // an update made it clearly slower: one sentence
  least_free?: { ram: number | null; vram: number | null } | null; // bytes still free at the tightest moment of the measure
}

export interface Note {
  code: string;
  blocks: boolean;
  text: string;
  ways: string[];
}

export type TankFigures = { total: number | null; reserve?: number; free: number | null } & Partial<Record<Part, number>>;

export interface Plan {
  level: Level;
  context: number;
  wanted_context: number;
  vram: TankFigures;
  ram: TankFigures;
  disk: TankFigures & { file: number; kind: string };
  speed: Speed | null;
  estimated: boolean;
  whole_on_card: boolean;
  measured?: Measured | null;
  notes: Note[];
  summary: string;
}

export interface PlanAnswer {
  detected: boolean;
  engine: string;
  model: { ref: string; revision: string; installed: boolean; size: number; read: boolean; architecture: string; mixture: boolean; experts: number; experts_used: number; layers: number; context_max: number; types: string[] };
  plan: Plan;
  machine: { cards: string[]; disk: { kind: string; read_speed: number | null }; unified: boolean };
  use: string;
}

/** What the planner works with, in `GET /machine`. */
export interface MachinePlacement {
  vram: number;
  ram: number;
  ram_speed: number | null;
  disk: { kind: string; total: number | null; free: number | null; read_speed: number | null };
  unified: boolean;
  use: string;
  uses: string[];
  reserve: Record<Place, number>;
  chosen: Place[];
}

export interface PlanQuestion {
  ref: string;
  revision?: string;
  size?: number;
  installed?: boolean;
  context?: number;
  insist?: boolean;
  exact?: boolean;
}

/** The address of a plan: only what is known is sent. */
export function planPath(engine: string, question: PlanQuestion): string {
  const query = new URLSearchParams({ ref: question.ref });
  if (question.revision) query.set("revision", question.revision);
  if (question.size) query.set("size", String(Math.round(question.size)));
  if (question.context) query.set("context", String(question.context));
  for (const flag of ["installed", "insist", "exact"] as const) if (question[flag]) query.set(flag, "1");
  return `/engines/${encodeURIComponent(engine)}/models/plan?${query.toString()}`;
}

export interface Layer {
  part: Part;
  bytes: number;
  share: number; // of the height of the tank
}

export interface Tank {
  place: Place;
  total: number;
  used: number; // by this model, what the disk keeps of it included
  room: number; // what a model may take: the total less what the rest of the PC keeps
  height: number; // of the tallest tank, 0 to 1
  reserve: number; // share of the height
  layers: Layer[]; // from the bottom
}

const ORDER: Record<Place, readonly Part[]> = {
  vram: ["overhead", "dense", "conversation", "vision", "draft", "experts", "lazy"],
  ram: ["overhead", "dense", "conversation", "vision", "draft", "experts", "lazy"],
  disk: ["experts", "lazy", "file"],
};
/** The smallest tank stays readable next to one eight times larger. */
const LEAST_HEIGHT = 0.36;

/** The tanks to draw: the video memory and the memory at one scale; the disk at its own, from the free space, since it is a hundred times larger.
 *  A machine without a graphics card has no first tank. What goes past a tank (a plan that is blocked) fills it to the brim. */
export function tanks(plan: Plan): Tank[] {
  const largest = Math.max(plan.vram.total ?? 0, plan.ram.total ?? 0, 1);
  const out: Tank[] = [];
  for (const place of ["vram", "ram", "disk"] as const) {
    const figures = plan[place];
    // the file is on the disk whatever happens; what is read there during the answers is a part of it
    const read = place === "disk" ? (figures.experts ?? 0) + (figures.lazy ?? 0) : 0;
    const sizes = place === "disk" ? { ...figures, file: Math.max(0, plan.disk.file - read) } : figures;
    const parts = ORDER[place].map((part) => ({ part, bytes: (sizes as Partial<Record<Part, number>>)[part] ?? 0 })).filter((one) => one.bytes > 0);
    const used = parts.reduce((sum, one) => sum + one.bytes, 0);
    const total = place === "disk" ? Math.max(used, plan.disk.free === null ? used * 4 : plan.disk.free) : (figures.total ?? 0);
    if (!total) continue;
    const scale = Math.max(total, used);
    out.push({
      place,
      total,
      used,
      room: Math.max(0, total - (figures.reserve ?? 0)),
      height: place === "disk" ? 1 : Math.max(LEAST_HEIGHT, total / largest),
      reserve: Math.min(1, (figures.reserve ?? 0) / total),
      layers: parts.map((one) => ({ ...one, share: one.bytes / scale })),
    });
  }
  return out;
}

export const SLOWEST = 0.5;
export const FASTEST = 200;

/** The place of a speed on the dial, 0 to 1: a logarithm, since 2 and 4 tokens a second differ as much as 40 and 80. */
export function dial(speed: number): number {
  const at = (Math.log10(Math.max(speed, SLOWEST)) - Math.log10(SLOWEST)) / (Math.log10(FASTEST) - Math.log10(SLOWEST));
  return Math.min(1, at);
}

/** The speed to compare with: the geometric middle of the range. */
export const middle = (speed: Speed): number => Math.sqrt(speed[0] * speed[1]);

/** How it feels to the one who reads the answer: a person reads about 5 tokens a second. */
export function pace(speed: Speed): "slow" | "reading" | "faster" {
  const value = middle(speed);
  return value < 4 ? "slow" : value < 9 ? "reading" : "faster";
}

/** « 12 – 24 », « 1,4 » when both ends read the same. */
export function speedText(speed: Speed, lang: string): string {
  const [low, high] = speed.map((value) => new Intl.NumberFormat(lang, { maximumFractionDigits: value < 9.95 ? 1 : 0 }).format(value));
  return low === high ? low : `${low} – ${high}`;
}

/** « 3 s », « 1 min 20 s »: a wait, in the units a person counts it in. */
export function waitText(seconds: number, lang: string): string {
  const unit = (value: number, name: "second" | "minute", digits = 0): string =>
    new Intl.NumberFormat(lang, { style: "unit", unit: name, unitDisplay: "short", maximumFractionDigits: digits }).format(value);
  if (seconds < 59.5) return unit(seconds, "second", seconds < 9.95 ? 1 : 0);
  const whole = Math.round(seconds);
  return unit(Math.floor(whole / 60), "minute") + (whole % 60 ? " " + unit(whole % 60, "second") : "");
}

/** The lengths of conversation to choose from, up to what the model was made for. */
export function contextSteps(longest: number): number[] {
  const steps = [4096, 8192, 16384, 32768, 65536, 131072, 262144, 524288, 1048576].filter((step) => step <= longest);
  return steps.length ? steps : [Math.max(1, longest)];
}

/** The faithfulness of a precision, 1 to 5, read in its name (« UD-Q4_K_XL », « 4.0bpw », « fp16 »); null when it says nothing. */
export function faithfulness(name: string): number | null {
  const text = name.toLowerCase();
  if (/(?:^|[^a-z0-9])(?:bf|fp|f)(?:16|32)(?![0-9])/.test(text)) return 5;
  const bits = /(\d+(?:\.\d+)?)[ _-]?bpw/.exec(text) ?? /(?:^|[^a-z0-9])i?q(\d)(?![0-9])/.exec(text) ?? /(?:^|[^a-z0-9])int(\d)(?![0-9])/.exec(text) ?? /(\d)bit/.exec(text);
  if (!bits) return null;
  const count = Number(bits[1]);
  return count >= 7.5 ? 5 : count >= 5 ? 4 : count >= 3.75 ? 3 : count >= 2.75 ? 2 : 1;
}

/** The short name of a precision: the end of a file name that says it, else the name as it is. */
export function precisionName(revision: string, name: string): string {
  const text = (revision || name).split("/").at(-1) ?? "";
  const found = /((?:UD-)?(?:I?Q\d[A-Z0-9_]*|(?:BF|FP|F)(?:16|32)|\d+(?:\.\d+)?bpw))/i.exec(text.replace(/\.gguf$/i, ""));
  return found ? found[1] : text.includes(":") ? text.slice(text.indexOf(":") + 1) : text;
}

/** The precision just lighter than this one, to propose when it does not fit. */
export function lighter<T extends { size_gb: number | null; fit: { level: string } | null }>(all: readonly T[], than: T): T | null {
  const smaller = all.filter((one) => one.size_gb !== null && than.size_gb !== null && one.size_gb < than.size_gb).sort((a, b) => (b.size_gb ?? 0) - (a.size_gb ?? 0));
  return smaller.find((one) => one.fit !== null && one.fit.level !== "too_big") ?? smaller.at(-1) ?? null;
}

/** A size of memory, in the gigabytes of the machine (a card « of 12 GB » has 12 × 2^30 bytes), without its unit. */
export function memoryText(bytes: number, lang: string): string {
  const value = bytes / 2 ** 30;
  return new Intl.NumberFormat(lang, { maximumFractionDigits: value < 9.95 ? 1 : 0 }).format(value);
}
