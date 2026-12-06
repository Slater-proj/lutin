// The tools around the durable memory (V2 UI-002): the doctor (MEMORY-016), the export and import (MEMORY-018) and the search of the original
// messages. Pure functions, tested in memory_tools.test.ts; the screens never invent what the server did not say.
import { catalogue, t, type MessageKey } from "./messages";

export interface Detail {
  id: string;
  text: string;
}

export interface Operation {
  id: string;
  action: string;
  memory: string;
  why: string;
  keep: string;
}

export interface Doctor {
  diagnosis: {
    size: { active: number; forgotten: number; versions: number; characters: number };
    counts: { duplicates: number; contradictions: number; broken_references: number; unused: number; stale: number; without_provenance: number };
    duplicates: { summary?: string; details: Detail[] }[];
    contradictions: { summary?: string; details: Detail[] }[];
    stale: { memory: string; text: string }[];
    always_loaded?: { tokens: number; notes_shown: number; notes_total: number };
  };
  plan: { operations: Operation[]; review: { summary?: string; details?: Detail[]; text?: string; why?: string }[] };
  backups: { name: string; created: string; memories: number; damaged?: boolean }[];
}

export interface Diff {
  operation: string;
  memory: string;
  why: string;
  before: { text: string; status: string; version: number };
  after: { text: string; status: string; version: number };
  keep?: { memory: string; text: string };
}

export interface ApplyReport {
  dry_run: boolean;
  backup: string | null;
  diff: Diff[];
  applied: unknown[];
}

export interface ImportReport {
  dry_run: boolean;
  imported: number;
  would_import: number;
  identical: number;
  conflicts: { memory: string; reason: string }[];
  refused: { memory: string | null; reason: string }[];
  same_text: { memory: string; local: string }[];
}

export interface Hit {
  text: string;
  date: string;
  date_source: string;
  type: string;
  source: { conversation: string; position: number; machine: string };
}

/** The text of every memory the diagnosis shows, by id, so that an operation of the plan (which names an id only) can show the note. */
export function textsOf(diagnosis: Doctor["diagnosis"]): Record<string, string> {
  const texts: Record<string, string> = {};
  for (const finding of [...diagnosis.duplicates, ...diagnosis.contradictions]) for (const detail of finding.details) texts[detail.id] = detail.text;
  for (const item of diagnosis.stale) texts[item.memory] = item.text;
  return texts;
}

/** The sentence of `prefix + value`, or the value as the server wrote it when this version has none: never hidden. */
export function wordOr(prefix: string, value: string): string {
  const key = prefix + value;
  return key in catalogue.en ? t(key as MessageKey) : value;
}

export type Parsed = { text: string } | { error: "empty" | "not_json" | "not_object" };

/** What a chosen file holds, before anything is sent (the text is kept, not the parsed value): the server checks that it is a memory export and that it was not altered. */
export function parseBundle(text: string): Parsed {
  if (!text.trim()) return { error: "empty" };
  let value: unknown;
  try {
    value = JSON.parse(text);
  } catch {
    return { error: "not_json" };
  }
  return value !== null && typeof value === "object" && !Array.isArray(value) ? { text: text.trim() } : { error: "not_object" };
}

/** The body of POST /memory-import around the text of the file, which stays as it is: the hash of an export covers its numbers (1.0), which
 *  parsing and writing the file again would change. `text` is a JSON object (`parseBundle` checked). */
export function importBody(text: string, dryRun: boolean): string {
  return `{"bundle":${text},"dry_run":${dryRun}}`;
}

/** `?q=…&type=…` of GET /message-search: only what is filled in; empty when there are no words (the server would refuse). */
export function searchQuery(fields: { q: string; type: string; since: string; until: string }): string {
  const words = fields.q.trim();
  if (!words) return "";
  const parts = [["q", words], ["type", fields.type], ["since", fields.since], ["until", fields.until]].filter(([, value]) => value);
  return "?" + parts.map(([key, value]) => `${key}=${encodeURIComponent(value)}`).join("&");
}

/** The name of the file of an export: « lutin-memory-2026-12-06.json », with the date of the export (its first ten characters). */
export function exportName(exported: string, project: string): string {
  const day = /^\d{4}-\d{2}-\d{2}/.test(exported) ? exported.slice(0, 10) : "";
  const place = project.replace(/[^A-Za-z0-9_-]/g, "");
  return ["lutin-memory", place, day].filter(Boolean).join("-") + ".json";
}

/** Offers a text as a file to save. */
export function saveText(name: string, text: string): void {
  const url = URL.createObjectURL(new Blob([text], { type: "application/json" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60000);
}
