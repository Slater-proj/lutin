// The conversations listed beside the Chat, the search among them, and the marks that say which ones work, wait or were not read yet.
import { api } from "./api";
import { markSeen, readSeen, tabTitle } from "./marks";
import type { Listed } from "./place";
import type { ConversationSummary, Status } from "./types";

export type Found = ConversationSummary & { extract: string };

export function createListing(liveId: () => string | null, openId: () => string | null = () => null) {
  let conversations = $state<ConversationSummary[]>([]);
  let remote = $state<Listed[]>([]); // the conversations of the paired machines that grant « lead » (ADR 0016, stage 6)
  let query = $state(""); // what is searched in the conversations (titles and texts, GET /conversations?q=)
  let found = $state<Found[] | null>(null);
  let searchTimer: ReturnType<typeof setTimeout> | undefined;
  let seen = $state<Record<string, string>>(readSeen()); // when each conversation was last seen, in this browser
  let activeNow = $state<string[]>([]);
  let waitingNow = $state<string[]>([]);

  async function loadList(): Promise<void> {
    const [here, others] = await Promise.all([
      api<{ conversations: ConversationSummary[] }>("GET", "/conversations"),
      api<{ conversations: { machine: string; machine_name: string; id: string; title: string }[] }>("GET", "/machines/conversations").catch(() => ({ conversations: [] })),
    ]);
    conversations = here.conversations;
    // The conversation open on this page is being read: what changed in it (its title proposed after the first answer, a rename, a pin) was seen
    // by the person, so leaving it must not leave a « new » mark behind.
    const open = here.conversations.find((entry) => entry.id === openId());
    if (open && seen[open.id] !== undefined && open.updated_at > seen[open.id]) seen = markSeen(open.id, open.updated_at);
    remote = others.conversations.map((entry) => ({ id: entry.id, title: entry.title, pinned: false, machine: entry.machine, machine_name: entry.machine_name }));
  }

  function onSearch(): void {
    clearTimeout(searchTimer);
    const words = query.trim();
    if (!words) {
      found = null;
      return;
    }
    searchTimer = setTimeout(async () => {
      const answer = await api<{ conversations: Found[] }>("GET", "/conversations?q=" + encodeURIComponent(words)).catch(() => null);
      if (answer && query.trim() === words) found = answer.conversations;
    }, 250);
  }

  /** The turns running and the approvals waiting, for the marks of the list; a turn that ended reads the list again (its date changed). */
  let doneUnseen = $state(false); // an answer ended while the tab was hidden: the tab says so until the person comes back
  const baseTitle = document.title || "Lutin";
  $effect(() => {
    const id = liveId();
    document.title = tabTitle(baseTitle, id !== null ? [...new Set([...activeNow, id])] : activeNow, waitingNow, doneUnseen);
  });

  async function followTurns(): Promise<void> {
    const now = await api<Status>("GET", "/status").catch(() => null);
    if (!now) return;
    const ended = activeNow.some((id) => !now.active_turns.includes(id));
    if (ended && document.hidden) doneUnseen = true;
    activeNow = now.active_turns;
    waitingNow = now.pending_approvals;
    if (ended) await loadList().catch(() => undefined);
  }

  return {
    get conversations() { return conversations; },
    get remote() { return remote; },
    get query() { return query; },
    set query(value: string) { query = value; },
    get found() { return found; },
    get seen() { return seen; },
    set seen(value: Record<string, string>) { seen = value; },
    get activeNow() { return activeNow; },
    get waitingNow() { return waitingNow; },
    get doneUnseen() { return doneUnseen; },
    set doneUnseen(value: boolean) { doneUnseen = value; },
    baseTitle,
    loadList,
    onSearch,
    followTurns,
    /** Stops the search still waiting to start. */
    dispose(): void {
      clearTimeout(searchTimer);
    },
  };
}
