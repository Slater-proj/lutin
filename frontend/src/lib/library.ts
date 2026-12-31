// The models of an engine as the Models screen asks for them, the same way for every engine (ADR 0020): `/engines/{id}/models*`. Pure functions
// (tested in library.test.ts).

import type { Compact } from "./placement";

export type FitLevel = "comfortable" | "good" | "tight" | "too_big";
export type Fit = { level: FitLevel | string; text: string; placement?: Compact } | null;

/** `free`: anyone may do what they want with the model; `note`: one sentence when the licence is its own. */
export type Licence = { name: string; free: boolean; note: string } | null;

/** One model, whatever the engine and the list (lutin.model_sources.entry). */
export interface Entry {
  id: string;
  name: string;
  revision: string;
  size_gb: number | null;
  approximate: boolean;
  fit: Fit;
  installed: boolean;
  installed_as: string; // its name on the engine once it is here (a repository's model is named after its file), "" before
  in_use: boolean;
  summary: string;
  download: { possible: boolean; reason: string; insist?: boolean }; // `insist`: refused for its speed alone, the person may try anyway
  has_variants: boolean;
  incomplete: boolean;
  removable: boolean;
  advised?: string; // among the precisions of a model: why this one is the one to take (whole, faithful, spread, lightest), "" for the others
  licence?: Licence; // null: its source does not say it
  strengths?: string[]; // the roles it is good at, when the source rates them (the catalogue of Lutin)
  // llama.cpp alone: a file used where another tool put it (never deleted by Lutin), that file away, what completes the model
  in_place?: boolean;
  missing?: boolean;
  adapters?: { name: string; strength: number; missing: boolean }[];
  draft?: string;
}

export interface SearchOptions {
  words: string;
  page?: number;
  order?: "recent" | "popular";
  community?: boolean;
  capability?: string;
  uncensored?: boolean; // only the models whose refusals were removed
}

const base = (engine: string): string => `/engines/${encodeURIComponent(engine)}/models`;

export const installedPath = (engine: string): string => base(engine);
export const recommendedPath = (engine: string, uncensored = false): string => `${base(engine)}/recommended${uncensored ? "?uncensored=1" : ""}`;
export const variantsPath = (engine: string, ref: string): string => `${base(engine)}/variants?ref=${encodeURIComponent(ref)}`;
export const downloadPath = (engine: string): string => `${base(engine)}/downloads`;
export const checkPath = (engine: string): string => `${base(engine)}/check`;
export const removePath = (engine: string, name: string): string => `${base(engine)}/${encodeURIComponent(name)}`;

/** The search: only what is asked is sent (the order, the other authors, a capability), so that the server's defaults hold otherwise. */
export function searchPath(engine: string, options: SearchOptions): string {
  const query = new URLSearchParams({ q: options.words.trim(), page: String(options.page ?? 1) });
  if (options.order && options.order !== "recent") query.set("order", options.order);
  if (options.community) query.set("community", "1");
  if (options.capability) query.set("capability", options.capability);
  if (options.uncensored) query.set("uncensored", "1");
  return `${base(engine)}/search?${query.toString()}`;
}

/** The name to give the server for this model: the one it has on the engine once it is here. */
export const nameHere = (entry: Pick<Entry, "id" | "installed" | "installed_as">): string => (entry.installed && entry.installed_as) || entry.id;

/** A model is offered for download only when the server says it can be; otherwise its reason is shown instead of the button. */
export function canDownload(entry: Pick<Entry, "download">): boolean {
  return entry.download.possible;
}

/** The body of a download: `confirm` is sent only once the person said yes; `revision` only when there is one to take. */
export function downloadBody(ref: string, revision: string, confirm: boolean): { ref: string; revision?: string; confirm: boolean } {
  return revision ? { ref, revision, confirm } : { ref, confirm };
}

/** What a person reads of a download: the name, then the precision after « @ » when the name does not end with it (a tag of Ollama does). */
export const downloadLabel = (ref: string, revision: string): string => ref + (revision && !ref.endsWith("-" + revision) ? " @ " + revision : "");

/** The part of a repository name that a person reads first: « author/Qwen3-8B-GGUF » → « Qwen3-8B » (the format suffix is noise in a list of GGUF files). */
export function shortName(repo: string): string {
  const name = repo.includes("/") ? repo.slice(repo.indexOf("/") + 1) : repo;
  return name.replace(/[-_.]?gguf$/i, "") || name;
}

/** The models to show: all of them, or (« suited to my machine ») those that are not too big, the tight ones included. */
export function sizesShown<T extends { fit: { level: string } | null }>(sizes: T[], fitsHere: boolean): T[] {
  return fitsHere ? sizes.filter((size) => size.fit?.level !== "too_big") : sizes;
}

/** The key of an entry in a list: the same repository can be offered with several files. */
export const entryKey = (entry: Pick<Entry, "id" | "revision">): string => entry.id + "@" + entry.revision;

/** The precision to take when a model has several (maintainer, 2026-11-22: « je vois des modèles mais pas de bouton pour les télécharger »): the
 *  heaviest that runs « comfortable » or « good » here and can be downloaded, as the recommendations of the server choose (the larger is the more
 *  capable). null when none does: the list is then shown without advice. */
/** The smallest real precision holds about 1.5 bits a parameter (IQ1_S): under 1 bit (0.12 GB a billion), a file is a part of the model
 *  (a multi-token prediction head, an adapter), not the model. */
const LEAST_GB_PER_BILLION = 0.12;

export function bestVariant<T extends Pick<Entry, "size_gb" | "fit" | "download" | "installed" | "advised">>(variants: readonly T[], paramsB: number | null = null): T | null {
  // The server planned every precision on this machine: it chose, with its reasons (lutin.fit_assistant.recommend).
  const chosen = variants.find((variant) => variant.advised);
  if (chosen) return chosen.download.possible && !chosen.installed ? chosen : null;
  const whole = (variant: T): boolean => paramsB === null || variant.size_gb === null || variant.size_gb === undefined || variant.size_gb >= paramsB * LEAST_GB_PER_BILLION;
  const fitting = variants.filter((variant) => (variant.fit?.level === "comfortable" || variant.fit?.level === "good") && variant.download.possible && !variant.installed && whole(variant));
  return fitting.reduce<T | null>((best, variant) => (best === null || (variant.size_gb ?? 0) > (best.size_gb ?? 0) ? variant : best), null);
}
