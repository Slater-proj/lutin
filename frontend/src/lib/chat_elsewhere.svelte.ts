// An answer that is written in the open conversation but not by this page (it was reloaded, or another device sent it): watched until it ends.
// On this machine it is also followed live from its first event (GET …/events?since=turn, V2 F-6): the page shows it being written.
import { api, followTurn } from "./api";
import { conversationPath } from "./place";
import { applyEvent, approvalOf, newTurn, type Approval, type LiveTurn } from "./turn";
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
  let rejoined = $state<LiveTurn | null>(null); // that answer as it is written, followed from its first event (this machine only)
  let following: AbortController | undefined;
  let lost = false; // the stream of that answer was cut for good: it is followed again once the server answers

  function stopFollowing(): void {
    following?.abort();
    following = undefined;
    rejoined = null;
  }

  /** Follows the answer in progress live. Its approval card is left to `waitingCards`, read from the server, so it is never shown twice. */
  function follow(id: string): void {
    stopFollowing();
    const controller = new AbortController();
    following = controller;
    lost = false;
    let state = newTurn();
    let over = false;
    rejoined = state;
    void followTurn(conversationPath("", id), (event) => {
      if (following !== controller) return;
      // Joined as an answer ended, the stream goes on with the next one: it is another answer, not the rest of this one.
      state = applyEvent(over ? newTurn() : state, event);
      over = event.type === "end";
      rejoined = { ...state, approval: null };
    }, controller.signal).catch(() => {
      if (following === controller) lost = true; // the watch goes on: the stored conversation is read at the end anyway
    });
  }

  function stopWatching(): void {
    if (watcher !== undefined) clearInterval(watcher);
    watcher = undefined;
    elsewhere = false;
    turn = undefined;
    waitingCards = [];
    stopFollowing();
  }

  /** Whether its answer is still being written; null when the server could not be asked (the network is away, it restarts): nothing is known then. */
  async function runningElsewhere(id: string): Promise<boolean | null> {
    const current = await api<Status>("GET", "/status").catch(() => null);
    if (source.conversationId() !== id) return null;
    if (current === null) return null;
    turn = current.turns?.find((entry) => entry.conversation === id);
    const running = current.active_turns.includes(id);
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
    if (source.writingHere()) return;
    const first = await runningElsewhere(id);
    if (first === false) return;
    if (source.conversationId() !== id) return; // another conversation was opened during the question: its own watch decides
    if (source.writingHere()) return; // a message was sent from here during the question: this page shows its answer already
    if (watcher !== undefined) clearInterval(watcher); // a watch started meanwhile for this same conversation is replaced, never left running
    const begin = (): void => {
      elsewhere = true;
      if (!source.where()) follow(id);
    };
    if (first) begin();
    let away = false; // the server could not be asked the last time
    const mine = setInterval(async () => {
      if (source.conversationId() !== id) return stopWatching();
      const running = await runningElsewhere(id);
      if (watcher !== mine) return; // replaced meanwhile
      if (source.writingHere()) return stopWatching(); // sent from here since: the page shows it already
      if (running === null) return void (away = true); // not known: one lost question is not the end of the answer
      if (running) {
        if (!elsewhere || (lost && away && !source.where())) begin(); // known at last, or its stream was lost with the network
        away = false;
        return;
      }
      stopWatching();
      const stored = await api<Conversation>("GET", `/conversations/${encodeURIComponent(id)}`).catch(() => null);
      if (stored && source.conversationId() === id) source.show(stored);
      await source.loadList().catch(() => undefined);
      source.onchanged();
    }, 2000);
    watcher = mine;
  }

  return {
    get elsewhere() { return elsewhere; },
    get turn() { return turn; },
    get waitingCards() { return waitingCards; },
    get rejoined() { return rejoined; },
    set waitingCards(value: Approval[]) { waitingCards = value; },
    stopWatching,
    watch,
  };
}
