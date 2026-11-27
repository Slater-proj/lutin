import { api } from "./api";
import type { Status } from "./types";

/** Asks the engine to start, then waits (up to thirty seconds) until the status says it runs. */
export async function startEngineAndWait(id: string): Promise<void> {
  await api("POST", `/engines/${encodeURIComponent(id)}/actions/start`, {});
  for (let tries = 0; tries < 30; tries += 1) {
    await new Promise((done) => setTimeout(done, 1000));
    const now = await api<Status>("GET", "/status").catch(() => null);
    if (now?.engine.running) break;
  }
}
