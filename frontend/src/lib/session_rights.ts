// How a refusal is told to a person. What the session may do is read once for every screen in lib/rights.svelte.ts.
import { ApiError } from "./api";
import { t } from "./messages";

/** A failure told to a person: the right missing, the server not reachable, or the sentence the server wrote. */
export function explainError(cause: unknown): string {
  if (cause instanceof ApiError) {
    if (cause.code === "configurator") return t("diag.not_here");
    return cause.message || (cause.code === "unreachable" ? t("error.unreachable") : t("error.generic", cause.code));
  }
  return t("error.generic", String(cause));
}
