// Where a conversation is forked from an answer: the stored messages are kept up to the end of that answer (the whole answer, its tool calls and results
// included). Pure function, tested in fork.test.ts. The server copies the messages 0..upto; `null` means « to the end ».
import type { Item } from "./turn";

/** The index of the last stored message of the answer at `position` in `items`: the one before the next request, or `null` for the last answer. */
export function forkPoint(items: Item[], position: number): number | null {
  for (let next = position + 1; next < items.length; next += 1) {
    const item = items[next];
    if (item.role === "user") return item.index - 1;
  }
  return null;
}
