// The diagnostics view (V2 UI-006): followed jobs, workspaces, local metrics and the replay of a conversation, as the routes of
// /api/v1 give them. Pure functions (tested in diagnostics.test.ts); the screen never guesses a state the server did not give.
import { catalogue, t, type MessageKey } from "./messages";

/** A followed job (GET /jobs): a long command the model started with `suivre`. `started` and `ended` are seconds since 1970. */
export interface FollowedJob {
  id: string;
  command: string;
  folder: string;
  conversation: string;
  pid: number | null;
  started: number;
  ended: number | null;
  exit: number | null;
  reason: string | null;
  timeout: number | null;
  running: boolean;
  seconds: number;
  output?: string;
}

export const OUTCOMES = ["running", "succeeded", "failed", "cancelled", "timeout", "log_full", "lutin_stopped", "lost", "unknown"] as const;
export type JobOutcome = (typeof OUTCOMES)[number];
const REASONS: readonly string[] = ["cancelled", "timeout", "log_full", "lutin_stopped", "lost"];

/** What became of a job: running while the server says so; else the reason it wrote; else its exit code. A job with neither is « unknown »,
 *  never a success. */
export function jobOutcome(job: Pick<FollowedJob, "running" | "exit" | "reason">): JobOutcome {
  if (job.running) return "running";
  if (job.reason) return REASONS.includes(job.reason) ? (job.reason as JobOutcome) : "unknown";
  if (job.exit === 0) return "succeeded";
  return job.exit === null || job.exit === undefined ? "unknown" : "failed";
}

/** « 5 s », « 2 min 5 s », « 1 h 2 min »; empty when the length is not known. The units are the same in French and English. */
export function duration(seconds: number | null | undefined, _lang: "en" | "fr"): string {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds) || seconds < 0) return "";
  const total = Math.round(seconds);
  if (total < 60) return `${total} s`;
  if (total < 3600) return `${Math.floor(total / 60)} min${total % 60 ? ` ${total % 60} s` : ""}`;
  const minutes = Math.floor((total % 3600) / 60);
  return `${Math.floor(total / 3600)} h${minutes ? ` ${minutes} min` : ""}`;
}

/** Seconds since 1970 → « 2026-12-05 09:07 » in the time of the browser; empty when there is no time. */
export function startedAt(seconds: number | null | undefined): string {
  if (!seconds) return "";
  const at = new Date(seconds * 1000);
  const two = (value: number): string => String(value).padStart(2, "0");
  return `${at.getFullYear()}-${two(at.getMonth() + 1)}-${two(at.getDate())} ${two(at.getHours())}:${two(at.getMinutes())}`;
}

/** How soon to read the jobs again: every 2 s while one runs; not at all when none does (nothing changes then by itself). */
export function pollDelay(jobs: Pick<FollowedJob, "running">[]): number | null {
  return jobs.some((job) => job.running) ? 2000 : null;
}

const REPLAY_BASE = "#/settings/diagnostics/";

/** The address of the replay of a conversation, so that a conversation can lead to it. */
export function replayLink(conversation: string): string {
  return REPLAY_BASE + encodeURIComponent(conversation);
}

/** The conversation the address asks to replay, or null. */
export function replayTarget(hash: string): string | null {
  if (!hash.startsWith(REPLAY_BASE)) return null;
  const rest = hash.slice(REPLAY_BASE.length);
  if (!rest) return null;
  try {
    return decodeURIComponent(rest);
  } catch {
    return null;
  }
}

/** The entries of a table of the metrics (`{name: figures}`) from the largest `measure` to the smallest, ties by name. */
export function ranked<T>(table: Record<string, T> | undefined | null, measure: (entry: T) => number): (T & { name: string })[] {
  return Object.entries(table ?? {})
    .map(([name, entry]) => ({ ...entry, name }))
    .sort((first, second) => measure(second) - measure(first) || first.name.localeCompare(second.name));
}

/** How many things an answer names: a list is counted, a number is taken as it is, anything else is none. */
export function countOf(value: unknown): number {
  if (Array.isArray(value)) return value.length;
  return typeof value === "number" && Number.isFinite(value) ? value : 0;
}

/** The `since=` of GET /metrics: the local time `days` back as « 2026-12-04T09:07:03 » (the stored events carry local times without a zone,
 *  and the server compares the texts); empty for the whole history. */
export function sinceIso(days: number, now: Date): string {
  if (!(days > 0)) return "";
  const at = new Date(now.getFullYear(), now.getMonth(), now.getDate() - days, now.getHours(), now.getMinutes(), now.getSeconds());
  const two = (value: number): string => String(value).padStart(2, "0");
  return `${at.getFullYear()}-${two(at.getMonth() + 1)}-${two(at.getDate())}T${two(at.getHours())}:${two(at.getMinutes())}:${two(at.getSeconds())}`;
}

/** What a turn of the replay or the metrics came to (OBS-002). Another value is shown as the server wrote it. */
export const TURN_OUTCOMES = ["completed", "failed", "stopped", "unfinished"] as const;

/** The categories of a failure (failures.CATEGORIES on the server, checked by tests/test_replay.py); each has its sentence in messages.ts. */
export const FAILURE_CATEGORIES = ["transport", "provider", "model", "tool", "validation", "permission", "security", "timeout", "cancel", "persistence", "context_overflow", "rate_limit", "dependency", "internal"] as const;

/** The kinds of leftovers GET /diagnostics reports (OBS-004); each has its sentence in messages.ts. */
export const LEFTOVER_KINDS = [
  "lost",
  "log_without_state",
  "unreadable_state",
  "unreadable_record",
  "original_gone",
  "work_missing",
  "folder_without_record",
  "folder_gone",
  "container_without_record",
] as const;

export interface Leftover {
  kind: string;
  id: string;
}

export interface Diagnostics {
  jobs: { count: number; running: number; finished: number; lost: number; log_bytes: number; leftovers: Leftover[] };
  ephemeral: { count: number; bytes: number; leftovers: Leftover[] };
  docker: { available: boolean; reason: string; count: number; containers: { id: string; workspace: string; state: string; size: string }[] | null; leftovers: Leftover[] };
  leftovers: number;
}

export interface Seconds {
  count: number;
  total: number;
  mean?: number;
  max?: number;
}

export interface Metrics {
  events: number;
  conversations: number;
  turns: { count: number; by_outcome: Record<string, number>; seconds: Seconds };
  tools: Record<string, { calls: number; completed: number; never_completed: number; failed: number; seconds: Seconds }>;
  models: Record<string, { turns: number; model_calls: number; generated_tokens: number; seconds: Seconds }>;
  failures: Record<string, { count: number; by_event: Record<string, number> }>;
  tokens: { generated: number; context_peak: number; model_calls: number };
  stored: boolean;
  notice: string;
}

export interface ReplayStep {
  seq: number;
  time: string;
  kind: string;
  category: string;
  summary: string;
  stage?: string;
}

export interface ReplayTurn {
  turn: number;
  started: string;
  ended: string;
  duration: number | null;
  outcome: string;
  failure: { seq: number; category: string } | null;
  never_completed: number[];
  stages: string[];
  steps: ReplayStep[];
}

export interface Replay {
  conversation: string;
  level: string;
  turns: ReplayTurn[];
  stored: boolean;
  notice: string;
}

/** The sentence of `prefix + value` (« diag.leftover. » + a kind), or the value itself when this version has no sentence for it: a state a
 *  newer server gives is shown as it is, never hidden. */
export function textOr(prefix: string, value: string): string {
  const key = prefix + value;
  return key in catalogue.en ? t(key as MessageKey) : value;
}
