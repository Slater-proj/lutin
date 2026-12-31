// The one queue of what waits for the person (3.0, C.1): the approvals asked by every conversation, task and mission at work, wherever the page is. Read
// from GET /status (who waits) and GET /conversations/{id}/approvals (what for). Pure functions, tested in approval_queue.test.ts.
import type { TurnState } from "./types";
import type { Approval } from "./turn";

export interface Waiting {
  conversation: string;
  /** The title of the conversation, the name of the task or of the mission. */
  name: string;
  holder: "conversation" | "task" | "mission";
  approval: Approval;
}

/** The queue, oldest conversation first in the order the server gives, each with its cards in theirs. */
export function queueOf(ids: readonly string[], cards: ReadonlyMap<string, readonly Approval[]>, turns: readonly TurnState[]): Waiting[] {
  return ids.flatMap((conversation) => {
    const turn = turns.find((entry) => entry.conversation === conversation);
    return (cards.get(conversation) ?? []).map((approval) => ({ conversation, name: turn?.name ?? "", holder: turn?.holder ?? "conversation", approval }));
  });
}

/** How many answers are waited for: the cards read, and one for each conversation whose cards are not read yet, so that the count never says « 0 » while
 *  something waits. */
export function waitingCount(ids: readonly string[], cards: ReadonlyMap<string, readonly Approval[]>): number {
  return ids.reduce((total, id) => total + Math.max(1, cards.get(id)?.length ?? 1), 0);
}
