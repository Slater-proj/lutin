// The sentence that says what went wrong with a request to the server.
import { ApiError } from "./api";
import { t } from "./messages";

export function explain(cause: unknown): string {
  if (cause instanceof ApiError) return cause.message || (cause.code === "unreachable" ? t("error.unreachable") : t("error.generic", cause.code));
  return t("error.generic", String(cause));
}
