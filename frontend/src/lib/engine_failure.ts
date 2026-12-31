/** What the page offers when the engine could not start a model: the server says which (`engine_start_failed`, docs/modernization/API_V1.md). */
import type { MessageKey } from "./messages";

export type EngineFailure = { reason: string; actions: string[] };

const OFFERS: Record<string, { label: MessageKey; href: string }> = {
  update_engine: { label: "failure.update_engine", href: "#/models/engines" },
  installed_models: { label: "failure.installed_models", href: "#/models/installed" },
  lighter_model: { label: "failure.lighter_model", href: "#/models/recommended" },
  free_memory: { label: "failure.free_memory", href: "#/machines/health" },
};

/** The offers this page knows, in the order of the server. */
export function offersOf(failure: EngineFailure): { label: MessageKey; href: string }[] {
  return failure.actions.flatMap((action) => (Object.hasOwn(OFFERS, action) ? [OFFERS[action]!] : []));
}

/** The details of an `engine_start_failed` error, read with care: another version of the server may say less. */
export function engineFailure(details: unknown): EngineFailure {
  const said = (details ?? {}) as { reason?: unknown; actions?: unknown };
  return {
    reason: typeof said.reason === "string" ? said.reason : "unknown",
    actions: Array.isArray(said.actions) ? said.actions.filter((action): action is string => typeof action === "string") : [],
  };
}
