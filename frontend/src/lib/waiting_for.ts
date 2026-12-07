// What a new answer waits for. The engine answers one request at a time: while another answer, a scheduled task or a mission is being written, the
// answer of this conversation has nothing to show yet. The page says what holds it (GET /status, `turns`) instead of a bare « Lutin travaille… ».
import type { MessageKey } from "./messages";
import type { TurnState } from "./types";

export interface WaitingFor {
  key: MessageKey; // « Lutin answers first in « {} » », « Lutin runs the task « {} » first »…
  name: string;
  more: number; // how many other turns hold the engine as well
  href: string; // where to see it
  link: MessageKey; // the words of the link
}

/** The turns that hold the engine, oldest first, leaving this page's own turn out: the ones that work on the model or prepare the request. A turn that
 * waits for an approval, runs a command or is being stopped does not use it. */
export function holders(turns: readonly TurnState[] | undefined, own: string | null): TurnState[] {
  return (turns ?? []).filter((turn) => turn.conversation !== own && (turn.state === "running" || turn.state === "stalled") && (turn.phase === "model" || turn.phase === "context"));
}

/** The sentence and the link for the answer of conversation `own`, or null when nothing holds the engine (the answer is then simply starting). */
export function waitingFor(turns: readonly TurnState[] | undefined, own: string | null): WaitingFor | null {
  const [first, ...others] = holders(turns, own);
  if (!first) return null;
  const kind = first.holder ?? "conversation";
  const common = { name: first.name ?? "", more: others.length };
  if (kind === "task") return { ...common, key: "chat.waits.task", href: "#/agents", link: "chat.waits.open_task" };
  if (kind === "mission") return { ...common, key: "chat.waits.mission", href: "#/agents", link: "chat.waits.open_mission" };
  return { ...common, key: "chat.waits.conversation", href: "#/chat/" + first.conversation, link: "chat.waits.open_conversation" };
}
