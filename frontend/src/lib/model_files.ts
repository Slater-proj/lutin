// What a person adds to the models of llama.cpp from this PC: a file another tool downloaded, LoRA adapters, a helper model
// (`/engines/llamacpp/{files,adapters,drafts}`, lutin.api_v1.model_files). Pure functions (tested in model_files.test.ts).
import type { Fit } from "./library";

export interface FoundFile {
  path: string;
  name: string;
  size_bytes: number | null;
  quantization: string;
  architecture: string;
  parts: number;
  projector: string; // the file beside it that lets it see images, "" when there is none
  fit: Fit;
  problem: string; // why it cannot be used
  listed_as: string; // its name in the list, when it is already there
}

export interface Found {
  folder: boolean;
  more: boolean;
  network: boolean;
  files: FoundFile[];
}

export interface Adapter {
  path: string;
  name: string;
  strength: number;
  missing: boolean;
}

export interface Adapters {
  model: string;
  possible: boolean;
  adapters: Adapter[];
}

export interface Drafts {
  model: string;
  draft: string;
  words: number | null;
  in_use: boolean;
  reason: string;
  possible: { name: string; size_bytes: number }[];
}

export const FILES = "/engines/llamacpp/files";
export const ADAPTERS = "/engines/llamacpp/adapters";
export const DRAFTS = "/engines/llamacpp/drafts";
export const forModel = (path: string, model: string): string => `${path}?model=${encodeURIComponent(model)}`;

/** Can this file be added: whole, readable, and not in the list yet? */
export const usable = (file: FoundFile): boolean => !file.problem && !file.listed_as;

/** What is ticked at first: the only file asked for; nothing in a folder, where the person chooses. */
export const firstChoice = (found: Found): string[] => (found.folder ? [] : found.files.filter(usable).map((file) => file.path));

/** The bytes of the files chosen: what a copy takes. */
export const weight = (found: Found, chosen: readonly string[]): number =>
  found.files.reduce((sum, file) => sum + (chosen.includes(file.path) ? (file.size_bytes ?? 0) : 0), 0);

/** The list of adapters to send, with one more, one less or another strength. */
export const sent = (adapters: readonly Adapter[]): { path: string; strength: number }[] => adapters.map(({ path, strength }) => ({ path, strength }));

export const STRENGTHS = { least: 0.05, most: 2, step: 0.05 } as const;

/** A strength typed or slid, kept in its bounds; 1 when it is not a number. */
export function strengthOf(value: unknown): number {
  const figure = Number(value);
  if (value === "" || !Number.isFinite(figure)) return 1;
  return Math.round(Math.min(STRENGTHS.most, Math.max(STRENGTHS.least, figure)) * 100) / 100;
}
