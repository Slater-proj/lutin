// The conversations listed beside the Chat, the search among them, and the marks that say which ones work, wait or were not read yet.
import { api } from "./api";
import { markSeen, readSeen } from "./marks";
import type { Listed } from "./place";
import type { ConversationSummary, Status } from "./types";

export type Found = ConversationSummary & { extract: string };

export function createListing(openId: () => string | null = () => null) {
  let conversations = $state<ConversationSummary[]>([]);
  let state = $state<"reading" | "read" | "failed">("reading"); // an empty list is only « no conversation » once it was read
  let remote = $state<Listed[]>([]); // the conversations of the paired machines that grant « lead » (ADR 0016, stage 6)
  let query = $state(""); // what is searched in the conversations (titles and texts, GET /conversations?q=)
  let found = $state<Found[] | null>(null);
  let searchFailed = $state(false); // the last search got no answer: the list says so instead of looking empty
  let searchTimer: ReturnType<typeof setTimeout> | undefined;
  let seen = $state<Record<string, string>>(readSeen()); // when each conversation was last seen, in this browser
  let activeNow = $state<string[]>([]);
  let waitingNow = $state<string[]>([]);

  let asked = 0; // each reading has its number: an answer that comes after that of a later one is dropped, it would bring an old title back
  let shown = 0; // the reading on screen: one that is only on its way (it may fail) drops nothing

  async function loadList(): Promise<void> {
    const turn = ++asked;
    const [here, others] = await Promise.all([
      api<{ conversations: ConversationSummary[] }>("GET", "/conversations").catch((cause: unknown) => {
        if (state === "reading") state = "failed";
        throw cause;
      }),
      api<{ conversations: { machine: string; machine_name: string; id: string; title: string }[] }>("GET", "/machines/conversations").catch(() => ({ conversations: [] })),
    ]);
    if (turn < shown) return;
    shown = turn;
    conversations = here.conversations;
    state = "read";
    // The conversation open on this page is being read: what changed in it (its title proposed after the first answer, a rename, a pin) was seen
    // by the person, so leaving it must not leave a « new » mark behind.
    const open = here.conversations.find((entry) => entry.id === openId());
    if (open && seen[open.id] !== undefined && open.updated_at > seen[open.id]) seen = markSeen(open.id, open.updated_at);
    remote = others.conversations.map((entry) => ({ id: entry.id, title: entry.title, pinned: false, machine: entry.machine, machine_name: entry.machine_name }));
    if (query.trim()) onSearch(); // a conversation renamed or deleted: the results shown follow it
  }

  function onSearch(): void {
    clearTimeout(searchTimer);
    const words = query.trim();
    if (!words) {
      found = null;
      searchFailed = false;
      return;
    }
    searchTimer = setTimeout(async () => {
      const answer = await api<{ conversations: Found[] }>("GET", "/conversations?q=" + encodeURIComponent(words)).catch(() => null);
      if (query.trim() !== words) return;
      searchFailed = answer === null;
      found = answer ? answer.conversations : null;
    }, 250);
  }

  /** The turns running and the approvals waiting, for the marks of the list, from what the shell read of /status (the tab mark is the shell's: App.svelte);
   * a turn that ended reads the list again (its date changed), and so does one whose conversation is not in it yet (made since). */
  async function followTurns(now: Pick<Status, "active_turns" | "pending_approvals">): Promise<void> {
    const ended = activeNow.some((id) => !now.active_turns.includes(id));
    const made = now.active_turns.some((id) => !activeNow.includes(id) && !conversations.some((entry) => entry.id === id)); // asked once: a temporary chat is never listed
    activeNow = now.active_turns;
    waitingNow = now.pending_approvals;
    if (ended || made || state === "failed") await loadList().catch(() => undefined);
  }

  return {
    get conversations() { return conversations; },
    get state() { return state; },
    get remote() { return remote; },
    get query() { return query; },
    set query(value: string) { query = value; },
    get found() { return found; },
    get searchFailed() { return searchFailed; },
    get seen() { return seen; },
    set seen(value: Record<string, string>) { seen = value; },
    get activeNow() { return activeNow; },
    get waitingNow() { return waitingNow; },
    loadList,
    onSearch,
    followTurns,
    /** Stops the search still waiting to start. */
    dispose(): void {
      clearTimeout(searchTimer);
    },
  };
}
