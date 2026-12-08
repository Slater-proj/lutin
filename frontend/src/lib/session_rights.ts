// What a session may do, and how a refusal is told: shared by the screens that offer an action only to a session with the configurator
// right (the server refuses it anyway; the button is simply not drawn, with a sentence saying why).
import { api, ApiError } from "./api";
import { t } from "./messages";

/** Whether this session holds the configurator right (GET /status). A status that cannot be read is « no »: nothing is offered by guess. */
export async function canConfigure(): Promise<boolean> {
  try {
    return (await api<{ access: { can_configure: boolean } }>("GET", "/status")).access.can_configure === true;
  } catch {
    return false;
  }
}

/** A failure told to a person: the right missing, the server not reachable, or the sentence the server wrote. */
export function explainError(cause: unknown): string {
  if (cause instanceof ApiError) {
    if (cause.code === "configurator") return t("diag.not_here");
    return cause.message || (cause.code === "unreachable" ? t("error.unreachable") : t("error.generic", cause.code));
  }
  return t("error.generic", String(cause));
}
