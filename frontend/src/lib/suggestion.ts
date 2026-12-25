// What the model suggests in a conversation: a connector of the catalogue, shown as a card under the call. The call only says which one and why; the card reads the catalogue
// (what it is, what it needs) and its button leads to the usual set-up in the store. Nothing here installs anything.

import { firstCharacters } from "./format";
import { api } from "./api";
import type { CatalogEntry } from "./catalog";

/** The name of the tool the model calls (the names of the tools are not translated). */
export const SUGGEST_TOOL = "suggerer_connecteur";

const REASON_MAX = 200;
const ID = /^[a-z0-9][a-z0-9-]{0,39}$/;

export interface Suggestion {
  connector: string;
  /** Why the model thinks it helps, as one short line of plain text (it is text written by the model: shown as a quote, never as markup). */
  reason: string;
}

/** The suggestion in a tool call, or null when the call is not one or says nothing usable. */
export function suggestionOf(name: string, args: unknown): Suggestion | null {
  if (name !== SUGGEST_TOOL || !args || typeof args !== "object") return null;
  const record = args as Record<string, unknown>;
  const connector = typeof record.connecteur === "string" ? record.connecteur.trim() : "";
  if (!ID.test(connector)) return null;
  const reason = typeof record.raison === "string" ? firstCharacters(record.raison.replace(/\s+/g, " ").trim(), REASON_MAX) : "";
  return { connector, reason };
}

/** Where the set-up of a connector opens: the connectors of the store, on that connector. */
export const setupLink = (connector: string): string => "#/extensions/store/connectors/" + encodeURIComponent(connector);

/** The connector named at the end of the address of the store (`#/extensions/store/connectors/github`), or "". */
export function connectorOf(hash: string): string {
  const parts = hash.replace(/^#\/?/, "").split("/");
  return parts[2] === "connectors" && ID.test(parts[3] ?? "") ? parts[3] : "";
}

const KEPT_MS = 30_000;
let kept: { at: number; entries: Promise<CatalogEntry[]> } | null = null;

/** The catalogue, read once for all the cards of a conversation (kept half a minute: a connector set up since then is seen soon enough). */
export function catalogue(now: number = Date.now(), read: () => Promise<CatalogEntry[]> = defaultRead): Promise<CatalogEntry[]> {
  if (kept && now - kept.at < KEPT_MS) return kept.entries;
  const entries = read();
  kept = { at: now, entries };
  entries.catch(() => {
    if (kept?.entries === entries) kept = null; // a failure is not kept
  });
  return entries;
}

const defaultRead = async (): Promise<CatalogEntry[]> => (await api<{ entries: CatalogEntry[] }>("GET", "/mcp-catalog")).entries;

/** Forget what was read (for the tests). */
export function forgetCatalogue(): void {
  kept = null;
}
