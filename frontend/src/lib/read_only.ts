// A device paired without the write right (SECURITY-017) follows what happens and changes nothing: the server refuses every change it asks for.
// The page says so first (one note in the shell, the Chat saying it where its composer would be) and reads a refusal as that reason.
import { t } from "./messages";
import type { Status } from "./types";

/** The code of the server's refusal of a change made from such a device (src/lutin/api_v1/routing.py). */
export const READ_ONLY_REFUSAL = "read_only_device";

/** Whether the shell shows the note of a device that only reads: on every screen but the Chat, which says it itself where its composer would be. */
export function showsShellNote(status: Status | null, area: string): boolean {
  return !!status?.access.read_only && area !== "chat";
}

/** The sentence of a failed request: the refusal of a read-only device is said in the language of the page, with the way out; anything else keeps the server's own words. */
export function refusalText(code: string, message: string): string {
  return code === READ_ONLY_REFUSAL ? t("readonly.refused") : message;
}
