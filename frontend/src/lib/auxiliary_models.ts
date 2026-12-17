// The auxiliary models of Settings (V2 PROVIDER-003): one optional model per small function, the main model answering when none is set or when it cannot.
// Pure functions (tested in auxiliary_models.test.ts); the texts are in messages.ts under `aux.*`.

export const AUX_FUNCTIONS = ["compression", "summaries", "search", "vision", "memory", "curation", "judge", "ranking", "extraction"] as const;
export type AuxFunction = (typeof AUX_FUNCTIONS)[number];
/** The functions Lutin calls a model for today (src/lutin/auxiliary_models.py): the others are kept by the server, not offered on screen. */
export const AUX_IN_USE: readonly AuxFunction[] = ["compression", "summaries", "search", "vision"];
export type AuxModels = Partial<Record<AuxFunction, string>>;

/** What the server stores: the entries that are set, trimmed; an empty box means « the general model, then the main one ». */
export function withEntry(current: AuxModels, name: AuxFunction, typed: string): AuxModels {
  const next: AuxModels = { ...current };
  const entry = typed.trim();
  if (entry) next[name] = entry;
  else delete next[name];
  return next;
}

/** The entries of an answer of the server, keeping only the known functions. */
export function entriesOf(value: unknown): AuxModels {
  const found: AuxModels = {};
  if (typeof value !== "object" || value === null) return found;
  for (const name of AUX_FUNCTIONS) {
    const entry = (value as Record<string, unknown>)[name];
    if (typeof entry === "string" && entry) found[name] = entry;
  }
  return found;
}
