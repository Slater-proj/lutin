// What this session may do, read once from GET /status and shared by every screen: the buttons that change something are drawn disabled
// (with one sentence saying why, see RightsNote) instead of being offered and then refused by the server, which checks anyway.
import { api } from "./api";

type Access = { can_configure: boolean; read_only?: boolean; here?: boolean; docker?: boolean };

/** `known`: the status was read; before that, and when it cannot be read, nothing is offered by guess. `configure`: the configurator
 *  right (the `configurator` routes); `here`: the session is on Lutin's own machine (the `local` routes); `readOnly`: a device paired
 *  without the write right, which changes nothing at all; `docker`: Lutin runs in a container (where one acts with a command). */
export const rights = $state({ known: false, configure: false, here: false, readOnly: false, docker: false });

const FRESH_MS = 30_000; // a right given or taken on another screen shows on the next screen opened after this
let pending: Promise<void> | null = null;
let readAt = 0;

/** Take the rights from a status the shell read anyway (App.svelte reads GET /status on its own rhythm). */
export function setRights(access: Access): void {
  rights.configure = access.can_configure === true;
  rights.here = access.here === true;
  rights.readOnly = access.read_only === true;
  rights.docker = access.docker === true;
  rights.known = true;
  readAt = Date.now();
  pending = Promise.resolve();
}

/** Read the rights again unless they were read in the last 30 seconds (`force`: read them now). Never rejects. */
export function loadRights(force = false): Promise<void> {
  if (pending && !force && Date.now() - readAt < FRESH_MS) return pending;
  readAt = Date.now();
  pending = api<{ access: Access }>("GET", "/status").then(
    (answer) => setRights(answer.access),
    () => {
      readAt = 0; // try again on the next screen
    },
  );
  return pending;
}

/** Whether a button needing `need` is offered: yes until the rights are read (the server still decides), then by the right. Read inside
 *  a template or a $derived, it follows the rights as they arrive. */
export function may(need: "configure" | "here" = "configure"): boolean {
  if (!rights.known) return true;
  return need === "here" ? rights.here : rights.configure;
}
