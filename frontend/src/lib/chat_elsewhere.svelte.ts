// An answer that is written in the open conversation but not by this page (it was reloaded, or another device sent it): watched until it ends.
import { api } from "./api";
import { approvalOf, type Approval } from "./turn";
import type { Conversation, Status, TurnState } from "./types";

export function createElsewhere(source: {
  conversationId: () => string | undefined; // the open conversation
  where: () => string; // the machine that holds it: "" for this one
  writingHere: () => boolean; // an answer is being written by this page
  show: (conversation: Conversation) => void; // the conversation read again, once the answer has ended
  loadList: () => Promise<void>;
  onchanged: () => void;
}) {
  let elsewhere = $state(false); // an answer is being written in this conversation, but not by this page (it was reloaded, or another device sent it)
  let turn = $state<TurnState | undefined>(undefined); // where that turn is, when the server says it: waiting for an approval this page cannot show, stalled, being stopped
  let watcher: ReturnType<typeof setInterval> | undefined;
  let waitingCards = $state<Approval[]>([]); // the cards that answer waits for, read again: a page opened while one waits can answer it (review of plan step 7)

  function stopWatching(): void {
    if (watcher !== undefined) clearInterval(watcher);
    watcher = undefined;
    elsewhere = false;
    turn = undefined;
    waitingCards = [];
  }

  async function runningElsewhere(id: string): Promise<boolean> {
    const current = await api<Status>("GET", "/status").catch(() => null);
    turn = current?.turns?.find((entry) => entry.conversation === id);
    const running = current?.active_turns.includes(id) ?? false;
    if (running && !source.where() && turn?.state === "waiting_approval") {
      const read = await api<{ approvals: Parameters<typeof approvalOf>[0][] }>("GET", `/conversations/${encodeURIComponent(id)}/approvals`).catch(() => null);
      if (read && source.conversationId() === id) waitingCards = read.approvals.map(approvalOf);
    } else {
      waitingCards = [];
    }
    return running;
  }

  /** After opening a conversation whose answer is still being written: wait for its end, then read what was stored. */
  async function watch(id: string): Promise<void> {
    stopWatching();
    if (source.writingHere() || !(await runningElsewhere(id))) return;
    if (source.conversationId() !== id) return; // another conversation was opened during the question: its own watch decides
    if (watcher !== undefined) clearInterval(watcher); // a watch started meanwhile for this same conversation is replaced, never left running
    elsewhere = true;
    watcher = setInterval(async () => {
      if (source.conversationId() !== id) return stopWatching();
      if (await runningElsewhere(id)) return;
      stopWatching();
      const stored = await api<Conversation>("GET", `/conversations/${encodeURIComponent(id)}`).catch(() => null);
      if (stored && source.conversationId() === id) source.show(stored);
      await source.loadList().catch(() => undefined);
      source.onchanged();
    }, 2000);
  }

  return {
    get elsewhere() { return elsewhere; },
    get turn() { return turn; },
    get waitingCards() { return waitingCards; },
    set waitingCards(value: Approval[]) { waitingCards = value; },
    stopWatching,
    watch,
  };
}
