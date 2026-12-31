<script lang="ts">
  // The Chat screen: the conversations, the one that is open, the answer as it is written, and what Lutin asks before it acts.
  import EngineFailureCard from "../components/EngineFailureCard.svelte";
  import type { EngineFailure } from "../lib/engine_failure";
  import { seenInterval } from "../lib/seen_interval";
  import { onMount, tick, untrack } from "svelte";
  import ChatThread from "../components/ChatThread.svelte";
  import Composer from "../components/Composer.svelte";
  import DeepNote from "../components/DeepNote.svelte";
  import DeepSwitch from "../components/DeepSwitch.svelte";
  import Splitter from "../components/Splitter.svelte";
  import { widthCss } from "../lib/layout.svelte";
  import ComposerPanels from "../components/ComposerPanels.svelte";
  import DockCards from "../components/DockCards.svelte";
  import OnlineAdvice from "../components/OnlineAdvice.svelte";
  import BriefCard from "../components/BriefCard.svelte";
  import RewindConversation, { type Rewound } from "../components/RewindConversation.svelte";
  import SecondAnswer from "../components/SecondAnswer.svelte";
  import SourcePanel from "../components/SourcePanel.svelte";
  import { madeBy, titleOf, type Creation, type CreationKind } from "../lib/creations";
  import type { SourceRef } from "../lib/sources";
  import ChatHeader from "../components/ChatHeader.svelte";
  import ConversationList from "../components/ConversationList.svelte";
  import Changes from "../components/Changes.svelte";
  import DeleteConversation from "../components/DeleteConversation.svelte";
  import MemoryWaiting from "../components/MemoryWaiting.svelte";
  import PlanCard from "../components/PlanCard.svelte";
  import FormCard from "../components/FormCard.svelte";
  import { chatAsk } from "../lib/chat_ask.svelte";
  import ReloadNotice from "../components/ReloadNotice.svelte";
  import { passMood } from "../lib/lutin_mood";
  import ModeChoice from "../components/ModeChoice.svelte";
  import ConsentCard from "../components/ConsentCard.svelte";
  import type { MenuLine } from "../components/Menu.svelte";
  import { onlineNow } from "../lib/online_now.svelte";
  import ReadOnlyHelp from "../components/ReadOnlyHelp.svelte";
  import ModelChoice from "../components/ModelChoice.svelte";
  import { nextPlace, otherPlace, picked, placeNote, type PlaceView } from "../lib/answer_place";
  import OtherPlace from "../components/OtherPlace.svelte";
  import ResearchCard from "../components/ResearchCard.svelte";
  import type { Depth, Research } from "../lib/research";
  import PlaceNote from "../components/PlaceNote.svelte";
  import { type Offer, written as asWritten } from "../lib/offers";
  import { settingsPath } from "../lib/settings";
  import { offered, parseOnline, type Advice, type OnlineChoice, type Refusal } from "../lib/online";
  import OptionNotes from "../components/OptionNotes.svelte";
  import ToolsChoice from "../components/ToolsChoice.svelte";
  import { changed } from "../lib/answer_style";
  import { api, forget, streamTurn } from "../lib/api";
  import { may } from "../lib/rights.svelte";
  import { fromStored, turnFields, uploading, type Attachment } from "../lib/attachments";
  import { conversationOf } from "../lib/address";
  import { areaOf } from "../lib/areas";
  import { latestOnly } from "../lib/latest";
  import { markSeen } from "../lib/marks";
  import { tabMark } from "../lib/tab_mark.svelte";
  import { waitingFor } from "../lib/waiting_for";
  import { startEngineAndWait } from "../lib/engine_start";
  import { explain } from "../lib/explain";
  import { newConversationOptions } from "../lib/new_options";
  import { createAttachments } from "../lib/chat_attachments.svelte";
  import { answering } from "../lib/sound_files";
  import { answerEnded } from "../lib/answer_notice";
  import { exportConversation } from "../lib/conversation_menu";
  import { createElsewhere } from "../lib/chat_elsewhere.svelte";
  import { rejoinCut } from "../lib/resume";
  import { leavesRecall, sentHistory, takesArrow } from "../lib/recall";
  import { createFollow } from "../lib/chat_follow.svelte";
  import { createModels } from "../lib/chat_models.svelte";
  import { createListing } from "../lib/chat_listing.svelte";
  import { AUTOMATIC, parseChoice } from "../lib/machines";
  import { approvalPath, byMachine, conversationPath } from "../lib/place";
  import { exportName, toMarkdown } from "../lib/export";
  import { exportHtmlName, toHtml } from "../lib/export_html";
  import { language, t } from "../lib/messages";
  import { firstCharacters, shorten } from "../lib/format";
  import { fieldKey, joined, joinedFiles, keptFields, typedSince, type Edit } from "../lib/kept_fields";
  import { holdsUnsaved } from "../lib/stale_page.svelte";
  import { saveText } from "../lib/save_file";
  import { batched } from "../lib/frame_batch";
    import { applyEvent, elsewhereNotice, newTurn, standsOn, storedToItems, type Item, type LiveTurn, type Sent } from "../lib/turn";
  import CloseNote from "../components/CloseNote.svelte";
  import ConversationTools, { type Part as ToolsPart } from "../components/ConversationTools.svelte";
  import { parse } from "../lib/slash";
  import { createSlashList } from "../lib/slash_list.svelte";
  import { runSlashCommand, type SlashContext } from "../lib/slash_run";
  import type { Conversation, ConversationOptions, Projects, SourceCheck, Status, TurnEvent } from "../lib/types";
  import { celebrated, firstAnswer } from "../lib/first_launch";
  import FirstAnswer from "../components/FirstAnswer.svelte";

  let { status, onchanged }: { status: Status | null; onchanged: () => void } = $props();

  let where = $state(""); // the machine that holds the open conversation: "" for this one
  let conversation = $state<Conversation | null>(null);
  let queue = $state<string[]>([]); // messages typed while an answer runs: sent one by one after it
  let projectCommands = $state<{ name: string; description: string }[]>([]); // the commands of a Claude project in the work folder
  let commandNotice = $state(""); // what a « / » command did
  let showHelp = $state(false);
  let toolsOpen = $state(false);
  let toolsPart = $state<ToolsPart>("files");

  function openTools(part: ToolsPart): void {
    toolsPart = part;
    toolsOpen = true;
  }

  function closeTools(): void {
    toolsOpen = false;
    document.querySelector<HTMLElement>(".tools-button")?.focus({ preventScroll: true });
  }

  /** A file was renamed, changed or deleted from its list: what the thread and the dock say of it is read again. */
  async function filesChanged(): Promise<void> {
    changesTick += 1;
    await reloadConversation();
  }
  let starting = $state(false); // the engine asked to start from the banner
  let verify = $state<SourceCheck | null>(null);
  let celebrating = $state(false); // the first answer of this Lutin: celebrated once (lib/first_launch.ts)
  let sentHere = $state<string[]>([]); // the « / » commands typed here (a conversation does not store them), for ↑ in an empty box
  let recallAt = -1; // which sent message the box shows: 0 is the last one, -1 none (ArrowUp, ArrowDown)
  let mission = $state<{ name: string; state: string } | null>(null); // the mission written in the open conversation, if any
  let live = $state<LiveTurn | null>(null);
  let pending = $state<({ text: string } & Sent) | null>(null);
  // The conversation the answer being written belongs to. Another one may be opened meanwhile: the answer is shown only in its own, and its end
  // does not replace the one the person is reading (the old page wrote it into whatever conversation was open).
  let liveAt = $state<{ id: string; at: string } | null>(null);
  const liveHere = $derived(liveAt !== null && conversation?.id === liveAt.id && where === liveAt.at);
  const shownLive = $derived(liveHere ? live : null);
  // Under the field, as LM Studio does: the figures of the answer being written, otherwise those of the last answer of this conversation.
  const meterContext = $derived(shownLive ? shownLive.tokens : (conversation?.context ?? null));
  const meterSpeed = $derived(shownLive ? shownLive.tokensPerSecond : (conversation?.speed?.write_tokens_per_s ?? null));
  const meterCached = $derived(shownLive ? null : (conversation?.speed?.cached_tokens ?? null)); // what the engine did not read again (2.1)
  const shownPending = $derived(liveHere ? pending : null);
  // What holds the engine while the answer being written has nothing to show yet: another answer, a scheduled task, a mission (GET /status).
  /** The answer this page writes in another conversation: its title, and the way there. */
  const otherAnswer = (at: { id: string; at: string }): { title: string; onopen: () => void } => ({ title: listing.conversations.find((entry) => entry.id === at.id)?.title || t("chat.untitled"), onopen: () => void open(at.id, at.at) });
  const waiting = $derived(shownLive ? waitingFor(status?.turns, liveAt?.id ?? null) : null);
  let draft = $state("");
  // The source a chip opened beside the conversation, and the chip that opened it (the focus goes back to it when the panel closes).
  let source = $state<SourceRef | null>(null);
  let sourceChip: HTMLElement | null = null;

  // The creation shown beside the conversation (ADR 0062). Its panel is loaded the first time one is opened.
  const loadCreationPanel = (): Promise<typeof import("../components/CreationPanel.svelte")> => import("../components/CreationPanel.svelte");
  let creation = $state("");
  const written = $derived(shownLive ? shownLive.blocks.map(madeBy).filter((made) => made !== null) : []); // by the answer being written

  let writingIn = ""; // the creation whose text the person is changing: another one does not take its place by itself

  function openCreation(id: string): void {
    source = null;
    comparing = null;
    creation = creation === id ? "" : id;
  }

  // What the model has just made opens by itself where both fit side by side; elsewhere its card is one press away.
  let shownWritten = 0;
  $effect(() => {
    const made = written;
    untrack(() => {
      if (made.length > shownWritten && !(creation && writingIn === creation) && matchMedia("(min-width: 1100px)").matches) {
        source = null;
        comparing = null;
        creation = made[made.length - 1].id;
      }
      shownWritten = made.length;
    });
  });

  async function openBeside(kind: CreationKind, language: string, text: string): Promise<void> {
    if (!conversation) return;
    try {
      const made = await api<Creation>("POST", "/creations", { conversation: conversation.id, kind, language, title: titleOf(kind, text, t(`creation.kind_${kind}`)), content: text });
      source = null;
      comparing = null;
      creation = made.id;
    } catch (cause) {
      problem = explain(cause);
    }
  }

  let proposed = ""; // the text Lutin put in the field last: another one takes its place while the person has not changed it

  /** A text Lutin proposes goes in the field, after what the person is writing there. */
  function propose(text: string): void {
    const free = !draft.trim() || draft === proposed;
    draft = free ? text : joined(draft, text);
    if (free) proposed = text;
  }

  function askAbout(text: string): void {
    propose(text);
    document.querySelector<HTMLTextAreaElement>("#message")?.focus();
  }

  function openSource(ref: SourceRef): void {
    creation = "";
    sourceChip = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    source = ref;
  }

  // The last answer and another model that answers the same request beside it (components/SecondAnswer.svelte).
  let comparing = $state<{ model: string; request: string; times: number } | null>(null);

  const openedConversation = $derived(conversation?.id ?? "");
  $effect(() => {
    void openedConversation; // another conversation: the passage of this one closes
    source = null;
    comparing = null;
    creation = "";
  });

  function closeSource(): void {
    source = null;
    sourceChip?.focus();
    sourceChip = null;
  }
  const slash = createSlashList({ draft: () => draft, project: () => projectCommands.map((command) => command.name), lang: language(), write: (text) => (draft = text) });
  let problem = $state("");
  let online = $state<OnlineChoice | null>(null); // the online model this conversation uses: the setting of Lutin stays on this machine
  let place = $state<PlaceView | null>(null); // where answers come from, for this conversation (the choice of Models › Online)
  let once = $state(false); // the next message alone goes to the other place
  let placeRead: Promise<void> = Promise.resolve();
  let refusal = $state<Refusal | null>(null); // what the gate did not let leave, until the person decides
  let advice = $state<Advice | null>(null); // an online model may do the last answer better
  let preparing = $state<OnlineChoice | null>(null); // the request being written for an online model, and which one
  let trouble = $state<{ message: string; failure: EngineFailure } | null>(null); // the engine could not start the model: what goes with that `problem`
  let unanswered = $state<"" | "here" | "online">(""); // the last request failed, on this machine or at a provider: the offer is by the field, there is no answer to put it under
  let listOpen = $state(false);
  let box = $state<HTMLTextAreaElement | null>(null);
  let renaming = $state(false);
  let options = $state<ConversationOptions | null>(null);
  let optionsToSend = $state<Partial<ConversationOptions>>({}); // chosen before the conversation exists: sent when the first message creates it
  let titleDraft = $state("");
  let changesTick = $state(0); // moved at the end of each turn: the changes of the last request are read again
  let titleBox = $state<HTMLInputElement | null>(null);
  let editing = $state<number | null>(null); // the stored position of the message being rewritten
  let cut = $state<number | null>(null); // while the new answer is written, what the conversation holds from there is that answer: it is shown as it comes, not twice

  // What the field holds belongs to the conversation on screen: it is put away with it, and comes back with it (lib/kept_fields.ts).
  let aside: { draft: string; files: Attachment[] } | null = null; // what was being written when an edit took the field: it comes back after the edit
  let entered = false; // the field holds what was kept for the conversation on screen
  let waitingQueue: string[] = []; // the messages kept for it: they leave once the page knows whether an answer is still being written there
  let visit = 0; // moved each time another conversation comes on screen
  let heldThen = ""; // what the field held when the conversation being read was asked for: what is typed since is for that one

  /** What the person is writing, the message being edited left out. */
  function writing(): { draft: string; files: Attachment[] } {
    const under = aside ?? { draft: "", files: [] };
    return editing !== null ? under : { draft: joined(draft, under.draft), files: joinedFiles(attached.list, under.files) };
  }

  /** The text of the field leaves, or its edit is given up: what it had put aside comes back. */
  function clearField(): void {
    draft = aside?.draft ?? "";
    attached.list = aside?.files ?? [];
    aside = null;
    editing = null;
  }

  /** The edit in progress, as it is kept until its message is on screen again. */
  const editNow = (): Edit | null => (editing === null ? null : { from: editing, said: conversation?.messages[editing]?.content ?? "", draft, files: [...attached.list] });

  /** Takes an edit up again; its message is no longer there, or says something else now: the text goes on as a new message. */
  function resumeEdit(edit: Edit | null): void {
    if (!edit) return;
    const message = conversation?.messages[edit.from];
    if (!held && editing === null && message?.role === "user" && (message.content ?? "") === edit.said) {
      aside = writing();
      draft = edit.draft;
      attached.list = edit.files;
      editing = edit.from;
    } else if (held || editing !== null) aside = { draft: joined(edit.draft, aside?.draft ?? ""), files: joinedFiles(edit.files, aside?.files ?? []) };
    else {
      draft = joined(edit.draft, draft);
      attached.list = joinedFiles(edit.files, attached.list);
    }
  }

  /** Keeps the field of the conversation on screen (a temporary chat keeps nothing). */
  function keepField(): void {
    if (entered && !temporary) keptFields.keep(fieldKey(conversation?.id ?? "", where), { ...writing(), edit: editNow(), queue: [...waitingQueue, ...queue] });
  }

  /** The field of the next conversation, before it comes on screen. `before`: what of the field belongs to the one that is left; what was typed since is for the next.
   *  Returns the edit it was left with, to take up again once its messages are there. */
  function changeField(key: string, before: string = draft): Edit | null {
    const text = editing === null && (held || !entered || draft !== before) ? draft : null;
    const files = held ? attached.list : [];
    if (text !== null) {
      draft = held && text === before ? "" : before;
      if (held) attached.list = [];
    }
    keepField();
    const kept = keptFields.take(key);
    aside = held ? kept : null; // the message that waits leaves as it was written
    draft = held ? (text ?? "") : joined(kept.draft, text ?? "");
    attached.list = held ? files : kept.files;
    editing = null;
    queue = [];
    waitingQueue = kept.queue;
    problem = kept.problem;
    entered = true;
    return kept.edit;
  }

  /** A message that did not leave comes back where it was written, with its files, still as an edit if it was one; what was typed since stays. */
  function giveBack(shown: boolean, key: string, text: string, files: Attachment[], from: number | null, cause: unknown): void {
    if (!shown) keptFields.giveBack(key, { draft: text, files, problem: explain(cause) });
    else if (editing !== null) aside = { draft: joined(text, aside?.draft ?? ""), files: joinedFiles(files, aside?.files ?? []) };
    else if (from !== null) {
      aside = writing();
      draft = text;
      attached.list = files;
      editing = from;
    } else {
      draft = joined(text, draft);
      heldThen = joined(text, heldThen); // it belongs here, even when another conversation is already being read
      attached.list = joinedFiles(files, attached.list);
    }
  }

  /** Reads the open conversation again from the machine that holds it: after an undo, or a produced file or image deleted from the thread. */
  async function reloadConversation(): Promise<void> {
    const id = conversation?.id;
    const machine = where;
    if (!id) return;
    const read = await api<Conversation>("GET", conversationPath(machine, id));
    if (showing(id, machine)) conversation = read; // not over another one opened meanwhile
  }

  /** Whether this conversation is the one on screen: an answer that comes after another one was opened must not be shown over it. */
  const showing = (id: string, machine = ""): boolean => !gone && conversation?.id === id && where === machine;

  const opening = latestOnly(); // two conversations clicked quickly: the slower answer of the first must not replace the second
  // The conversation asked for, from the click (or the address) until it is on screen or could not be read: what is sent meanwhile waits for it.
  let reading: { id: string; machine: string; settled: Promise<void> } | null = null;

  const watching = createElsewhere({
    conversationId: () => conversation?.id,
    where: () => where,
    writingHere: () => liveHere, // an answer written by this page in another conversation does not hide the one written here from elsewhere
    show: (stored) => {
      conversation = stored;
      if (!sending) refusal = askedBefore(stored);
    },
    loadList: () => listing.loadList(),
    onchanged: () => onchanged(),
  });

  let sending = $state(false); // from the press on « Send » to the end of the answer: nothing else leaves meanwhile
  const busy = $derived(sending || live !== null || watching.elsewhere);
  // an answer rejoined after a reload is shown live: what it already stored after the person's message is not shown twice
  const rejoinedCut = $derived(watching.rejoined && conversation ? rejoinCut(conversation.messages, watching.turn?.messages_from) : undefined);
  const items = $derived(storedToItems((conversation?.messages ?? []).slice(0, liveHere ? (cut ?? undefined) : rejoinedCut)));
  const stuck = $derived(standsOn(conversation?.messages ?? []) !== null); // the last request failed: what waits after it does not leave by itself
  const creationStamp = $derived(written.filter((made) => made.id === creation).length + items.length * 1000); // the open one may have changed: read again

  const whoAnswers = $derived(answering(where ? "" : (conversation?.id ?? ""), online)); // for a recording: which model has to hear it
  let attachProblem = ""; // the last one said: files added again take it away, and leave any other problem in place
  function sayAttachProblem(text: string): void {
    if (text || problem === attachProblem) problem = text;
    attachProblem = text;
  }
  const attached = createAttachments({
    where: () => where,
    answering: () => whoAnswers,
    fail: sayAttachProblem,
    away: (key, done, why) => {
      if (aside?.files.some((file) => file.key === key)) {
        aside.files = aside.files.flatMap((file) => (file.key !== key ? [file] : done ? [{ ...file, ...done }] : []));
        if (why) sayAttachProblem(why);
      } else keptFields.settle(key, done, why); // its conversation was left: it is ready there
    },
  });

  async function guarded(action: () => Promise<void>): Promise<void> {
    try {
      problem = "";
      await action();
    } catch (cause) {
      problem = explain(cause);
      listOpen = false; // on a narrow screen the list covers the dock: the problem must be seen
    }
  }

  let gone = false; // the screen was left

  /** Puts the open conversation in the address (a reload or a bookmark opens it again) and tells the shell, whose « Chat » link then comes back to it. */
  function showAddress(id: string | null): void {
    // a conversation still being read when the person leaves the Chat must not pull the address back to it: another screen would stay open under a chat address.
    // The address changes at the press, this screen leaves a moment later: in between, it is the address that says where the person goes.
    if (!gone && areaOf(location.hash) === "chat") history.replaceState(null, "", id ? "#/chat/" + id : "#/chat");
    dispatchEvent(new CustomEvent<string | null>("lutin-chat-open", { detail: id }));
  }

  const modelList = createModels();
  const listing = createListing(() => (where === "" ? (conversation?.id ?? null) : null));
  // The marks of the list follow what the shell read of /status; the mark of the tab is the shell's, which only needs to know what this page writes.
  $effect(() => {
    const now = status;
    if (now) untrack(() => void listing.followTurns(now));
  });
  // The list of the models was read while the engine did not answer (busy, or started since): it is empty, not true. Read again once the engine runs.
  $effect(() => {
    if (status?.engine.running) untrack(() => { if (modelList.failed || modelList.models?.running === false) void modelList.loadModels().catch(() => undefined); });
  });
  $effect(() => {
    onlineNow.name = online?.name ?? "";
    return () => (onlineNow.name = "");
  });
  // A model can leave the menus while it is in use.
  $effect(() => {
    const providers = modelList.online?.providers;
    if (!providers) return;
    untrack(() => {
      if (online && !offered(modelList.online).some((entry) => entry.id === online?.engine && entry.chosen.includes(online.model))) online = null;
    });
  });
  // The engine runs but the model to use is not on this machine: said in the thread before the person types (an error after sending is late).
  const modelNotice = $derived.by(() => {
    const choices = modelList.choices;
    if (!choices || online || where || !status?.engine.running || !modelList.models?.running) return "";
    if (choices.local.length === 0 && choices.groups.length === 0) return t("chat.no_model_notice");
    return choices.missing && !choices.missing.off ? t("chat.model_missing_notice", choices.missing.model) : "";
  });
  const hosts = $derived(byMachine(listing.remote));
  const hostName = $derived(listing.remote.find((entry) => entry.machine === where)?.machine_name ?? modelList.paired?.machines.find((entry) => entry.id === where)?.name ?? "");

  /** The title the model gives a new conversation after its first answer (as the old page did); the first words of the message stay if it cannot. */
  async function nameConversation(id: string): Promise<void> {
    const named = await api<{ title: string; applied: boolean }>("POST", `/conversations/${encodeURIComponent(id)}/ai-title`, {}).catch(() => null);
    if (!named?.applied) return;
    if (conversation?.id === id && !where) conversation = { ...conversation, title: named.title };
    await listing.loadList().catch(() => undefined);
  }

  let changes = 0;
  let changing: Promise<unknown> = Promise.resolve();

  /** Changes options of the open conversation (or of the next one); true when the server kept them, false when it refused (`problem` says why). */
  async function changeOptions(patch: Partial<ConversationOptions>): Promise<boolean> {
    if (options) options = { ...options, ...patch };
    if (conversation === null) {
      optionsToSend = { ...optionsToSend, ...patch };
      return true;
    }
    const id = conversation.id;
    let kept = false;
    // one after the other, and only the answer to the last one is shown: two quick changes would undo each other
    const mine = ++changes;
    const before = changing;
    let done = (): void => undefined;
    changing = new Promise<void>((resolve) => (done = resolve));
    await before;
    await guarded(async () => {
      try {
        const now = await api<ConversationOptions>("PATCH", `/conversations/${encodeURIComponent(id)}/options`, patch);
        if (showing(id) && mine === changes) options = now; // never over those of another conversation opened meanwhile: they say what is approved without asking
        kept = true;
      } catch (cause) {
        // The change was shown at once; the server did not keep it: what is on screen must be what the server holds, above all for an approval.
        const held = await api<ConversationOptions>("GET", `/conversations/${encodeURIComponent(id)}/options`).catch(() => null);
        if (held && showing(id)) options = held;
        throw cause;
      }
    });
    done();
    return kept;
  }

  /** Opens a conversation of this machine, or of the paired machine `machine`: that one keeps it, runs its turns and has its own options. */
  async function open(id: string, machine = ""): Promise<void> {
    const ticket = opening.begin();
    heldThen = draft;
    let settle = (): void => undefined;
    const mine = { id, machine, settled: new Promise<void>((resolve) => (settle = resolve)) };
    reading = mine;
    const settled = (): void => {
      if (reading === mine) reading = null;
      settle();
    };
    await guarded(async () => {
      let read: Conversation;
      try {
        read = await api<Conversation>("GET", conversationPath(machine, id));
      } catch (cause) {
        // A bookmark of a conversation that is gone: the page says so, and its address stops naming it (a reload would only say it again).
        if (!machine && opening.current(ticket) && conversationOf(location.hash) === id) showAddress(null);
        throw cause;
      }
      if (!opening.current(ticket)) return; // another conversation was clicked since: its answer is the one to show
      let edit = null;
      if (showing(id, machine)) {
        edit = editNow();
        cancelEdit();
      } else {
        edit = changeField(fieldKey(id, machine), heldThen);
        discardTemporary();
        visit += 1;
        verify = null; // the sources checked for an answer of the conversation left
        commandNotice = ""; // and what a « / » command said there
      }
      temporaryNext = false;
      conversation = read;
      where = machine;
      resumeEdit(edit);
      refusal = machine ? null : askedBefore(read);
      advice = null;
      unanswered = "";
      preparing = null;
      online = null;
      if (!machine) placeRead = settlePlace(id);
      // What the screen held for the conversation left is cleared as this one is shown, not after its options are read: a rename, an edit
      // or a file attached once the conversation is on screen is not undone by the end of the opening (CI on Linux, Python 3.10: the
      // title box opened by a click in that moment was shut again).
      listOpen = false;
      renaming = false;
      showAddress(machine ? null : id); // one of another machine is not kept in the address
      if (!machine) listing.seen = markSeen(id, read.updated_at);
      toolsOpen = false;
      mission = null;
      settled();
      const readOptions = machine ? null : await api<ConversationOptions>("GET", `/conversations/${encodeURIComponent(id)}/options`);
      if (!opening.current(ticket)) return;
      options = readOptions;
      optionsToSend = {};
      if (!machine) void api<{ missions: { name: string; state: string; conversation: string }[] }>("GET", "/missions").then((answer) => (mission = answer.missions.find((entry) => entry.conversation === id) ?? null), () => undefined);
      if (machine) watching.stopWatching();
      else await watching.watch(id);
    });
    settled(); // not read, or another one was asked for since
    if (!opening.current(ticket)) return;
    if (!entered) {
      const why = problem; // the conversation of the address could not be read: the field is the one of a new conversation
      changeField("");
      problem = why;
    } else if (waitingQueue.length && showing(id, machine)) {
      await placeRead;
      if (!opening.current(ticket)) return;
      queue = [...waitingQueue, ...queue];
      waitingQueue = [];
    }
  }

  /** Who answers this conversation (null: the next one), and the online model it starts with unless something was chosen in it. */
  async function settlePlace(id: string | null): Promise<void> {
    once = false;
    const read = await api<PlaceView>("GET", id ? "/online/place?conversation=" + encodeURIComponent(id) : nextPlace(optionsToSend)).catch(() => null);
    if ((conversation?.id ?? null) !== id || where) return; // another conversation is on screen now
    place = read;
    online = read?.first === "online" ? read.online : null;
  }

  let temporaryNext = $state(false); // the next conversation is a temporary chat: made at the first message, kept in memory only
  const temporary = $derived(temporaryNext || !!conversation?.temporary);

  /** A temporary chat that is left is deleted at once (the server also forgets it when it restarts). */
  function discardTemporary(): void {
    if (conversation?.temporary) forget(`/conversations/${encodeURIComponent(conversation.id)}`);
  }

  function startTemporary(): void {
    startNew();
    temporaryNext = true;
  }

  $effect(() => {
    const what = chatAsk.what; // asked from the Ctrl+K palette; the style is for the menu of the mode
    if (what !== "temporary" && what !== "research") return;
    chatAsk.what = "";
    untrack(() => {
      if (status?.access.read_only) return;
      if (what === "temporary") startTemporary();
      else startNew();
      void tick().then(() => {
        if (what === "research") deep = true; // once the conversation left has put its own switch away
        box?.focus();
      });
    });
  });

  function startNew(): void {
    const along = temporary ? writing() : null; // a temporary chat keeps nothing: what is being written goes on in the next one
    changeField("");
    if (along) {
      draft = joined(draft, along.draft);
      attached.list = joinedFiles(attached.list, along.files);
    }
    discardTemporary();
    visit += 1;
    verify = null;
    commandNotice = "";
    temporaryNext = false;
    opening.begin(); // a conversation still loading does not come back over the new one
    reading = null;
    watching.stopWatching();
    conversation = null;
    where = "";
    problem = "";
    online = null;
    optionsToSend = {};
    placeRead = settlePlace(null);
    refusal = null;
    advice = null;
    unanswered = "";
    preparing = null;
    toolsOpen = false;
    mission = null;
    showAddress(null);
    listOpen = false;
    renaming = false;
    optionsToSend = {};
    void guarded(async () => {
      options = await newConversationOptions();
    });
  }

  function startRename(): void {
    if (!conversation) return;
    titleDraft = conversation.title;
    renaming = true;
  }

  async function saveRename(): Promise<void> {
    if (!renaming) return; // Enter then the loss of focus: saved once
    renaming = false;
    const current = conversation;
    const machine = where;
    const title = titleDraft.trim();
    if (!current || !title || title === current.title) return;
    await guarded(async () => {
      const changed = await api<Conversation>("PATCH", conversationPath(machine, current.id), { title });
      changesTick += 1; // its folder took the new name: the changed files and the lists are read again
      if (showing(current.id, machine)) conversation = changed; // leaving the title for another conversation is what saves it
      await listing.loadList();
    });
  }

  function onTitleKey(event: KeyboardEvent): void {
    if (event.key === "Escape") renaming = false;
  }

  async function togglePin(): Promise<void> {
    const current = conversation;
    const machine = where;
    if (!current) return;
    await guarded(async () => {
      const changed = await api<Conversation>("PATCH", conversationPath(machine, current.id), { pinned: !current.pinned });
      if (showing(current.id, machine)) conversation = changed;
      await listing.loadList();
    });
  }

  // What the menu of the list does with a conversation, open or not (this machine's own).
  async function change(id: string, body: { title: string } | { pinned: boolean }): Promise<void> {
    await guarded(async () => {
      const changed = await api<Conversation>("PATCH", `/conversations/${encodeURIComponent(id)}`, body);
      changesTick += 1;
      if (conversation?.id === id && !where) conversation = changed;
      await listing.loadList();
    });
  }

  async function duplicate(id: string): Promise<void> {
    await guarded(async () => {
      const made = await api<{ id: string }>("POST", `/conversations/${encodeURIComponent(id)}/fork`, {});
      await listing.loadList();
      await open(made.id);
    });
  }

  /** In another project, the next answers work in that folder: its automatic approvals are off again, so the options shown are read again. */
  async function move(id: string, project: string): Promise<void> {
    await guarded(async () => {
      await api("PATCH", `/conversations/${encodeURIComponent(id)}`, { project });
      await listing.loadList();
      if (!showing(id)) return;
      const now = await api<ConversationOptions>("GET", `/conversations/${encodeURIComponent(id)}/options`);
      if (showing(id)) options = now;
    });
  }

  async function exportAs(id: string, format: "md" | "html"): Promise<void> {
    await guarded(() => exportConversation(id, format));
  }

  let projects = $state<Projects | null>(null);
  const projectNow = $derived(listing.conversations.find((entry) => entry.id === conversation?.id)?.project || projects?.current || "");
  const loadProjects = (): void => void api<Projects>("GET", "/projects").then((answer) => (projects = answer), () => undefined);

  function startEdit(item: Extract<Item, { role: "user" }>): void {
    const stored = conversation?.messages[item.index];
    aside = writing();
    editing = item.index;
    draft = item.text;
    attached.list = stored ? fromStored(stored) : []; // answering again from this message needs what was sent with it
    box?.focus();
  }

  /** Answers again from the last request: the same text and files, in the place of that message. What is being written stays in the field. */
  function regenerate(by: OnlineChoice | null = online): void {
    const last = [...items].reverse().find((item): item is Extract<Item, { role: "user" }> => item.role === "user");
    if (!last || busy) return;
    const stored = conversation?.messages[last.index];
    void send(last.text, by, { from: last.index, files: stored ? fromStored(stored) : [] });
  }

  /** « Branch »: a new conversation that starts as this one, up to the end of the answer (`upto`, null: to the end); it opens at once, the first one is untouched. */
  async function forkConversation(upto: number | null): Promise<void> {
    const id = conversation?.id;
    if (!id || busy || where) return;
    await guarded(async () => {
      const made = await api<{ id: string }>("POST", `/conversations/${encodeURIComponent(id)}/fork`, upto === null ? {} : { upto });
      await listing.loadList();
      await open(made.id);
    });
  }

  let rewinding = $state<Extract<Item, { role: "user" }> | null>(null); // the request to go back before, its dialog open

  function askRewind(index: number): void {
    rewinding = items.find((item): item is Extract<Item, { role: "user" }> => item.role === "user" && item.index === index) ?? null;
  }

  /** The conversation went back: it is read again, and the request comes back in the field, to be said another way. */
  async function rewound(done: Rewound): Promise<void> {
    const text = rewinding?.text ?? "";
    rewinding = null;
    advice = null;
    unanswered = "";
    refusal = null;
    await reloadConversation();
    await listing.loadList().catch(() => undefined);
    changesTick += 1;
    if (!draft.trim()) draft = text;
    problem = done.skipped.length ? t("rewind.skipped", done.skipped.join(", ")) : "";
    box?.focus();
  }

  function cancelEdit(): void {
    if (editing !== null) clearField();
  }

  let deleting = $state<{ id: string; title: string } | null>(null); // the conversation whose deletion dialog is open (this machine's own)

  function remove(entry: { id: string; title: string }, machine = ""): void {
    // A conversation of this machine opens a dialog that also offers the files it created; one of another machine keeps the plain question.
    if (machine === "") deleting = entry;
    else if (confirm(t("chat.delete_confirm", entry.title || t("chat.untitled")))) void erase(entry, machine, []);
  }

  /** Deletes the conversation; `trash` are the files the person ticked in the dialog (empty: no file is touched). */
  async function erase(entry: { id: string; title: string }, machine: string, trash: string[]): Promise<void> {
    deleting = null;
    await guarded(async () => {
      if (trash.length) await api("POST", `${conversationPath(machine, entry.id)}/delete`, { trash_files: trash });
      else await api("DELETE", conversationPath(machine, entry.id));
      if (showing(entry.id, machine)) startNew(); // the same clean page as « New conversation »: address, options, watching
      keptFields.forget(fieldKey(entry.id, machine));
      await listing.loadList();
    });
  }

  // The plan was approved (ADR 0032): the next message starts the work at once.
  function carryOutPlan(id: string): void {
    sendAnswers(id, t("plan.go")); // a message of its own: what is typed, an edit and the attached files stay as they are
  }

  // The person answered the form the model put to them (lutin.forms): the answers are the next message, sent at once. They are a message of their own:
  // what the field holds, a message being edited and the files attached stay as they are (the answers must never replace an earlier message).
  function sendAnswers(id: string, message: string): void {
    if (!showing(id)) keptFields.giveBack(fieldKey(id, ""), { queue: [message] }); // another conversation was opened meanwhile: they leave when this one is opened again
    else if (busy) queue = [...queue, message]; // an answer began meanwhile
    else void send(message);
  }

  /** What the field holds goes to the model of the conversation, or to the other place when that was switched on for it. */
  function sendTyped(text?: string): Promise<void> {
    const by = once ? (online ? null : (place?.online ?? null)) : online;
    return send(text, by);
  }

  let making: Promise<Conversation> | null = null; // the conversation being made: asked for twice, it is made once

  /** The open conversation, made now when there is none: the first message, or the first research, makes it. */
  function ensureConversation(): Promise<Conversation> {
    if (conversation !== null) return Promise.resolve(conversation);
    making ??= makeConversation().finally(() => (making = null));
    return making;
  }

  async function makeConversation(): Promise<Conversation> {
    const asked = visit;
    const chosen = optionsToSend;
    const made = await api<Conversation>("POST", "/conversations", temporaryNext ? { temporary: true } : {});
    if (!gone && visit === asked) {
      // still the page it was asked for: it does not come over another conversation opened meanwhile
      conversation = made;
      temporaryNext = false;
      keptFields.forget("");
      if (!made.temporary) showAddress(made.id); // its address too (a temporary chat has none: a reload starts afresh)
    }
    if (Object.keys(chosen).length) {
      const now = await api<ConversationOptions>("PATCH", `/conversations/${encodeURIComponent(made.id)}/options`, chosen);
      if (showing(made.id)) {
        options = now;
        optionsToSend = {};
      }
    }
    return made;
  }

  // --- deep research (ADR 0063)
  let deep = $state(false); // the next message is a question to look into
  let depth = $state<Depth>("normal");
  let research = $state<Research | null>(null);
  let researchStarts = false; // its conversation is being made for it
  $effect(() => {
    const id = openedConversation;
    research = null;
    if (!researchStarts) deep = false; // the switch was for the conversation left
    if (!id || where) return;
    api<{ research: Research | null }>("GET", `/conversations/${encodeURIComponent(id)}/research`)
      .then((found) => {
        if (conversation?.id === id && !where && !research) research = found.research;
      })
      .catch(() => undefined); // the conversation reads without it
  });

  async function startResearch(): Promise<void> {
    const question = draft.trim();
    if (!question || busy) return;
    researchStarts = true;
    sending = true;
    const asked = visit;
    draft = ""; // a research takes no file: those of the field stay for the next message
    await guarded(async () => {
      const fresh = conversation === null;
      let id = conversation?.id ?? "";
      let temporary = false;
      try {
        ({ id, temporary = false } = await ensureConversation());
        const found = await api<Research>("POST", `/conversations/${encodeURIComponent(id)}/research`, { question, depth });
        if (showing(id)) {
          deep = false;
          research = found;
        }
      } catch (cause) {
        const shown = !gone && visit === asked;
        giveBack(shown, id, question, [], null, cause);
        if (shown) throw cause;
        return;
      } finally {
        sending = false;
      }
      if (fresh && !temporary) void change(id, { title: shorten(question, 60) });
      follow.toBottom();
    });
    researchStarts = false;
  }

  /** The report is written (or the card was put away): the conversation holds it, and it opens beside where both fit. */
  async function researched(made: string): Promise<void> {
    research = null;
    if (!made) return;
    await reloadConversation();
    await listing.loadList();
    if (matchMedia("(min-width: 1100px)").matches) {
      source = null;
      comparing = null;
      creation = made;
    }
  }

  /** Sends what the field holds, or `answers` (a form's, a queued message, a request asked `again` in the place of the stored one), which leave the
   *  field, the edit and the attached files alone. `by`: the online model that answers this message, null for this machine. */
  async function send(answers?: string, by: OnlineChoice | null = online, again: { from: number; files: Attachment[] } | null = null, goesOn = false): Promise<void> {
    // `goesOn`: no message, the last answer goes on from its last word
    const own = answers === undefined;
    const message = (own ? draft : answers).trim();
    if ((!message && !goesOn) || busy || (own && uploading(attached.list))) return;
    once = false;
    refusal = null;
    advice = null;
    unanswered = "";
    preparing = null;
    const fresh = !conversation?.messages.length; // this message makes the conversation (or is the first it keeps): once answered, it is named from what it says
    const at = where; // a new conversation is always one of this machine
    const asked = visit;
    const from = own ? editing : (again?.from ?? null);
    const sent = own ? attached.list : (again?.files ?? []);
    const repeated = from !== null && conversation?.messages[from]?.content === message; // the same request: its answer was not good enough
    const stored = conversation?.messages.length ?? 0;
    if (own) clearField(); // at once: a second press on Enter finds nothing to send
    sending = true;
    await guarded(async () => {
      let id = conversation?.id ?? "";
      try {
        ({ id } = await ensureConversation());
      } catch (cause) {
        sending = false;
        const shown = !gone && visit === asked;
        giveBack(shown, id, message, sent, from, cause);
        if (shown) throw cause;
        return;
      }
      cut = from ?? stored;
      liveAt = { id, at };
      const began = Date.now();
      if (!goesOn) pending = { text: message, images: sent.filter((item) => item.kind === "image").map((item) => item.id), files: sent.filter((item) => item.kind === "document").map((item) => ({ id: item.id, name: item.name })) };
      live = newTurn();
      tabMark.writing = id; // until this answer ends, wherever the person goes: the server may not have listed it yet when they leave the Chat
      setTimeout(() => void modelList.readLoaded(), 1000); // the turn has started on the server: the pill says « loading » at once when the model is not there
      // The pieces of the answer are drawn once per frame (lib/frame_batch.ts), not one by one.
      const frames = batched<TurnEvent>((events) => {
        if (live) live = events.reduce(applyEvent, live);
      });
      try {
        await streamTurn(conversationPath(at, id), { ...(goesOn ? { continue: true } : { message, ...(from === null ? (at === "" ? { queue: true } : {}) : { replace_from: from }), ...turnFields(sent) }), ...(by && at === "" ? { engine: by.engine, model: by.model, ...(by.brief ? { brief: by.brief } : {}) } : {}) }, (event) => {
          if (event.type === "start") dispatchEvent(new Event("lutin-status")); // the server runs it now: the shell reads what runs, so that its mark outlives this screen
          frames.push(event);
        });
        frames.flush();
      } catch (cause) {
        frames.flush();
        const shown = showing(id, at);
        // refused before anything was written: the message is given back (a request asked again is still in the conversation)
        if (live !== null && live.blocks.length === 0 && !again && !goesOn) giveBack(shown, fieldKey(id, at), message, sent, from, cause);
        if (shown) throw cause;
      } finally {
        const failed = live?.blocks.find((block) => block.kind === "error");
        const failure = failed?.message ?? "";
        if (failed?.engine) trouble = { message: failure, failure: failed.engine };
        // What is stored is the truth: the conversation is read again, whether the stream ended well or was cut.
        const stored = await api<Conversation>("GET", conversationPath(at, id)).catch(() => null);
        if (stored && where === at && conversation?.id === id) conversation = stored;          // the person may be reading another conversation now
        if (stored && !at) listing.seen = markSeen(id, stored.updated_at);
        if (fresh && stored?.messages.some((message) => message.role === "assistant") && !at && !failure && !stored.temporary) void nameConversation(id);
        if (stored && !at && !failure && !stored.temporary) celebrateFirst(stored);
        cut = null;
        pending = null;
        live = null;
        liveAt = null;
        if (tabMark.writing === id) tabMark.writing = null;
        sending = false;
        if (document.hidden) tabMark.doneUnseen = true; // ended while the person was in another tab
        answerEnded(began, stored?.title ?? "", !!failed);
        if (failed && conversation?.id === id) {
          // The conversation says it itself, and will say it tomorrow; by the field only when it does not hold it (another machine, an older Lutin).
          if (failed.refused) refusal = { rule: "", place: "", host: "", project: "", preview: "", ...failed.refusal, message: failure, asked: by };
          else if (!stored || !standsOn(stored.messages)) problem = failure;
        } else if (failed && !failed.refused && (!stored || !standsOn(stored.messages))) keptFields.giveBack(fieldKey(id, at), { problem: failure }); // said when that conversation is opened again
        if (by) void modelList.readOnline(); // what it cost
        else if (at === "" && !failed?.refused) void askAdvice(id, repeated);
        if (failed && !failed.refused && at === "" && conversation?.id === id) unanswered = by ? "online" : "here";
        passMood(failure ? "angry" : "happy"); // the logo is glad for a moment, or cross when the engine failed
        changesTick += 1;
        void modelList.readLoaded(); // a turn loads the model: the answer to « is it in memory » has changed
        await listing.loadList().catch(() => undefined);
        onchanged();
      }
    });
  }

  /** The first answer of the first conversation of this Lutin: a small celebration, once in this browser. */
  function celebrateFirst(stored: Conversation): void {
    const answers = stored.messages.filter((item) => item.role === "assistant" && typeof item.content === "string" && item.content.trim()).length;
    let storage: Storage | null = null;
    try {
      storage = localStorage;
    } catch {
      return; // nothing can be kept: it would come again
    }
    if (answers < 1 || !firstAnswer(listing.conversations.length, answers - 1, storage)) return;
    celebrated(storage);
    celebrating = true;
  }

  async function stop(): Promise<void> {
    const waited = [...waitingQueue, ...queue]; // Stop means stop: what waited after the answer does not leave either, it goes back in the field
    queue = waitingQueue = [];
    if (waited.length) giveBack(true, "", waited.join("\n\n"), [], null, null);
    // the button stops the answer on screen; when there is none, the one this page writes in another conversation
    const target = live !== null && liveAt && !liveHere && !watching.elsewhere ? liveAt : conversation ? { id: conversation.id, at: where } : null;
    if (target && !showing(target.id, target.at)) {
      const kept = keptFields.take(fieldKey(target.id, target.at)); // the same for what waited there
      keptFields.giveBack(fieldKey(target.id, target.at), { ...kept, draft: joined(kept.queue.join("\n\n"), kept.draft), queue: [] });
    }
    if (target) await guarded(async () => void (await api("POST", conversationPath(target.at, target.id) + "/stop", {})));
  }

  async function answerApproval(approved: boolean, remember: "once" | "chat" | "always" = "once", restore = false): Promise<void> {
    const approval = shownLive?.approval ?? watching.waitingCards[0]; // the card on screen
    if (!approval) return;
    await guarded(async () => {
      await api("POST", approvalPath(where, approval.id), { approved, remember, ...(restore ? { restore_auto_approval: true } : {}) });
      if (live?.approval?.id === approval.id) live = { ...live, approval: null }; // the next card may have come before this answer: it stays
      watching.waitingCards = watching.waitingCards.filter((card) => card.id !== approval.id);
    });
  }

  /** Would an online model do this answer better? Asked once the answer of this machine is there; `again`: it had already been asked for again. */
  async function askAdvice(id: string, again: boolean): Promise<void> {
    if (!offered(modelList.online).length) return;
    const path = `/conversations/${encodeURIComponent(id)}/online-advice`;
    const here = (): boolean => conversation?.id === id && !busy;
    let answer = await api<{ advice: Advice | null; reread?: boolean }>("GET", path + (again ? "?again=1" : "")).catch(() => null);
    // the person asked for it: the model of this machine rereads its answer, and the line comes only when it doubts
    if (answer?.reread && here()) answer = await api<{ advice: Advice | null }>("POST", path, {}).catch(() => null);
    if (here()) advice = answer?.advice ?? null;
  }

  function takeAdvice(taken: boolean): void {
    const by = advice;
    const local = unanswered === "online";
    advice = null;
    unanswered = "";
    if (taken && local) return regenerate(null); // this request only: the conversation keeps its online model
    if (taken && by) regenerate({ engine: by.engine, name: by.name, model: by.model });
  }

  /** A model of this machine writes the last request again so that it stands alone; the person sends it, or not. */
  function prepare(): void {
    const provider = offered(modelList.online)[0];
    const model = provider?.chosen[0];
    const by = advice ?? online ?? (provider && model ? { engine: provider.id, name: provider.name, model } : null);
    advice = null;
    unanswered = "";
    if (by) preparing = { engine: by.engine, name: by.name, model: by.model };
  }

  /** The next messages of this conversation go to this online model; null: this machine again. */
  function chooseOnline(choice: OnlineChoice | null): void {
    online = choice;
    refusal = null;
    placeRead = choosePlace(picked(choice, place));
  }

  /** Where this conversation is answered, and by which online model: kept with its options, then read again to know who answers now. */
  async function choosePlace(patch: Partial<ConversationOptions>): Promise<void> {
    const id = conversation?.id ?? null;
    if (Object.keys(patch).length) await changeOptions(patch);
    if ((conversation?.id ?? null) === id) await settlePlace(id);
  }

  /** The request of this conversation that waits for a « yes », as its card shows it. */
  function askedBefore(read: Conversation): Refusal | null {
    const kept = standsOn(read.messages);
    if (kept?.kind !== "refusal") return null;
    const { engine = "", model = "", ...rest } = kept.refusal ?? {};
    const name = modelList.online?.providers.find((provider) => provider.id === engine)?.name ?? engine;
    return { rule: "", place: "", host: "", project: "", preview: "", ...rest, message: kept.text, asked: engine && model ? { engine, name, model } : null };
  }

  /** A setting proposed under an answer is accepted: written, then the work goes on as the offer said. */
  async function takeOffer(offer: Offer): Promise<boolean> {
    if (busy) return false;
    let kept = false;
    if (offer.scope === "conversation") kept = await changeOptions(asWritten(offer) as Partial<ConversationOptions>);
    else
      await guarded(async () => {
        await api("PATCH", settingsPath(offer.setting), asWritten(offer));
        kept = true;
        onchanged();
      });
    if (!kept) return false;
    const last = items.at(-1);
    if (offer.then === "again") regenerate();
    else if (offer.then === "continue" && last?.role === "assistant" && last.unfinished) void send("", online, null, true);
    else if (offer.then === "continue") void send(t("offer.go_on"));
    return true;
  }

  const localModel = $derived(modelList.choices && modelList.choices.local.length + modelList.choices.groups.length > 0 ? (modelList.models?.current ?? "") : "");

  const onlineLines = (ask: (by: OnlineChoice) => void): MenuLine[] =>
    place?.mode === "local_only" ? [] : offered(modelList.online).flatMap((provider): MenuLine[] => [
      { heading: provider.name },
      ...provider.chosen.map((model): MenuLine => ({ label: model, icon: "cloud", onselect: () => ask({ engine: provider.id, name: provider.name, model }) })),
    ]);

  /** An earlier answer asked again online: in a branch that ends there, so that nothing said since is lost. */
  async function redoInBranch(upto: number, by: OnlineChoice): Promise<void> {
    const from = conversation?.id;
    await forkConversation(upto);
    if (conversation && conversation.id !== from) regenerate(by);
  }

  const redoOnline = $derived.by<MenuLine[]>(() => {
    const lines = onlineLines((by) => regenerate(by));
    return lines.length ? [...lines, { separator: true }, { label: t("brief.prepare_first"), icon: "pencil", hint: t("brief.prepare_hint"), onselect: prepare }] : lines;
  });

  /** The other models of this machine, to have the last request answered by one of them beside the answer: offered from two models on. */
  const beside = $derived.by<MenuLine[]>(() => {
    const now = parseChoice(modelList.choices?.current ?? "");
    const others = (modelList.choices?.local ?? []).filter((model) => now.machine !== "" || model !== now.model);
    return others.map((model): MenuLine => ({ label: model, onselect: () => compareWith(model) }));
  });

  function compareWith(model: string): void {
    source = null;
    creation = "";
    const asked = items.filter((item) => item.role === "user").at(-1);
    const text = asked?.role === "user" ? asked.text.replace(/\s+/g, " ").trim() : "";
    comparing = { model, request: shorten(text, 111), times: (comparing?.times ?? 0) + 1 };
  }

  function closeComparison(): void {
    comparing = null;
    [...document.querySelectorAll<HTMLElement>(".thread .others")].at(-1)?.focus();
  }

  async function chooseModel(value: string): Promise<void> {
    const far = parseOnline(value, modelList.online?.providers ?? []);
    chooseOnline(far);
    const automatic = !!modelList.models?.automatic;
    // picked by hand here: the model this conversation had for itself (its style) gives way
    if (!far && options?.style?.model) await changeOptions({ style: changed(options.style, { model: "" }) });
    if (value === AUTOMATIC) {
      if (!automatic) await guarded(async () => {
        await api("PATCH", "/settings", { routing: true });
        await modelList.loadModels();
      });
      return;
    }
    if (far || (value === modelList.choices?.current && !automatic)) return;
    const { machine, model } = parseChoice(value); // a model of another machine: that machine answers (as on the old page)
    await guarded(async () => {
      await api("PATCH", "/settings", { model, machine });
      await modelList.loadModels();
      onchanged();
    });
  }

  function suggest(text: string): void {
    draft = text;
    box?.focus();
  }

  /** The « / » button: the list as if « / » had been typed; over a message being written, the help, so that nothing written is lost. */
  function showCommands(): void {
    if (draft.trim() && !draft.trimStart().startsWith("/")) showHelp = !showHelp;
    else suggest("/");
  }

  async function startEngine(): Promise<void> {
    if (!status) return;
    starting = true;
    await guarded(async () => {
      await startEngineAndWait(status!.engine.id);
      onchanged();
    });
    starting = false;
  }

  async function pinMessage(index: number, pinned: boolean): Promise<void> {
    const id = conversation?.id;
    if (!id || where) return;
    await guarded(async () => {
      await api("PATCH", `/conversations/${encodeURIComponent(id)}/messages/${index}`, { pinned });
      await reloadConversation();
    });
  }

  /** Another version of a request, with what followed it: the conversation of that version is the one that goes on. */
  async function showVersion(index: number, at: number): Promise<void> {
    await changeMessage("PUT", `${index}/version`, { at });
  }

  /** The person's own text in the place of an answer. True once it is kept. */
  async function correctAnswer(index: number, content: string): Promise<boolean> {
    return changeMessage("PATCH", `${index}`, { content });
  }

  async function changeMessage(method: "PUT" | "PATCH", path: string, body: object): Promise<boolean> {
    const id = conversation?.id;
    if (!id || where || busy) return false;
    let kept = false;
    await guarded(async () => {
      const changed = await api<Conversation>(method, `/conversations/${encodeURIComponent(id)}/messages/${path}`, body);
      kept = true;
      if (!showing(id)) return;
      clearAdvice();
      conversation = changed;
    });
    return kept;
  }

  /** What was said about the answer that was on screen does not hold for another one. */
  function clearAdvice(): void {
    if (editing !== null) clearField();
    advice = null;
    unanswered = "";
    refusal = null;
    preparing = null;
  }

  let verifying = $state(false); // a « Verify » is being searched (a few seconds): its button says so and waits
  async function verifyAnswer(question: string): Promise<void> {
    if (verifying) return;
    verifying = true;
    const asked = conversation?.id;
    await guarded(async () => {
      const found = await api<SourceCheck>("POST", "/web-search/preview", { q: firstCharacters(question, 300) });
      if (conversation?.id === asked) verify = found; // not over another conversation opened meanwhile
    });
    verifying = false;
  }

  function onKey(event: KeyboardEvent): void {
    // ↑ in an empty box brings back what was sent in this conversation, ↓ goes forward again (as a terminal does); typing leaves that
    const sent = sentHistory(conversation?.messages ?? [], sentHere);
    if (recallAt >= 0 && draft !== sent[sent.length - 1 - recallAt]) recallAt = -1; // the text was changed another way (paste, drop)
    const field = event.currentTarget as HTMLTextAreaElement;
    const modified = event.shiftKey || event.altKey || event.ctrlKey || event.metaKey;
    if (takesArrow(event.key, modified, { value: field.value, start: field.selectionStart, end: field.selectionEnd }, recallAt >= 0, sent.length)) {
      event.preventDefault();
      recallAt = event.key === "ArrowUp" ? Math.min(recallAt + 1, sent.length - 1) : recallAt - 1;
      draft = recallAt >= 0 ? sent[sent.length - 1 - recallAt] : "";
      void tick().then(() => field.setSelectionRange(field.value.length, field.value.length)); // the caret at the end of what came back
      return;
    }
    if (leavesRecall(event.key)) recallAt = -1;
    if (slash.onKey(event)) return;
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      void submitDraft();
    }
  }

  function onSubmit(event: SubmitEvent): void {
    event.preventDefault();
    void submitDraft();
  }

  let held = false; // a message waits for the conversation being read

  /** The conversation being read is on screen: true. False when it could not be read or the person went elsewhere: what is typed stays in the field. */
  async function onceRead(): Promise<boolean> {
    if (!reading) return true;
    if (held || editing !== null) return false; // sent once; an edit belongs to the conversation that is being left
    held = true;
    const { id, machine } = reading;
    while (reading) await reading.settled;
    held = false;
    return showing(id, machine);
  }

  let pressed: string | null = null; // what the field held when Enter was pressed, while what it needs is still being read
  let pressedAgain = false; // Enter was pressed again on something typed meanwhile: it is another message, which leaves after

  /** What « send » does: a « / » command is carried out here; a message typed while an answer runs waits in the queue and leaves after it. A second press
   *  on the same text is not a second message. */
  async function submitDraft(): Promise<void> {
    if (pressed !== null) {
      if (typedSince(pressed, draft).trim()) pressedAgain = true;
      return;
    }
    const asked = visit;
    pressed = draft;
    pressedAgain = false;
    await submit(draft).finally(() => (pressed = null));
    if (pressedAgain && visit === asked && !gone && draft.trim()) await submitDraft();
  }

  /** Does `leave` with the text Enter was pressed on in the field; what was typed since stays there. The wait before it is short, not nothing: on a busy
   *  machine the words typed during it left in place of the message. */
  function withPressed(text: string, leave: () => void): void {
    const [now, since] = [draft, typedSince(text, draft)];
    draft = text;
    leave();
    if (draft === text) draft = now; // it did not leave
    else {
      heldThen = joined(draft, typedSince(text, heldThen)); // it left: another conversation asked for meanwhile does not find it here as a draft
      if (since) draft = joined(draft, since);
    }
  }

  async function submit(text: string): Promise<void> {
    if (!text.trim() || !(await onceRead())) return;
    await making?.catch(() => undefined); // the conversation of the message before is being made: this one waits in it
    if (!draft.trim()) return; // taken back meanwhile
    const typed = text.trim();
    recallAt = -1;
    const parsed = parse(typed, projectCommands.map((command) => command.name));
    if (parsed) {
      sentHere = [...sentHere.filter((text) => text !== typed), typed].slice(-50); // a command is not stored in the conversation: ↑ can bring it back
      withPressed(text, () => void runSlashCommand(parsed, slashContext));
      return;
    }
    if (busy) {
      if (!attached.list.length && editing === null) {
        withPressed(text, () => {
          queue = [...queue, typed];
          clearField();
        });
      } else commandNotice = t("chat.wait_to_send"); // files or an edit leave with the next message, once this answer ends
      return;
    }
    if (deep && !where && !research && editing === null) return withPressed(text, () => void startResearch()); // read by the model of this machine, whoever answers the conversation
    const asked = visit;
    await placeRead; // who answers is known before the message leaves
    if (visit === asked && !gone && draft.trim()) withPressed(text, () => void sendTyped()); // another conversation came on screen: what was typed is kept with its own
  }

  $effect(() => {
    // The queue leaves one message at a time, each once the previous answer has ended.
    if (!busy && queue.length && !problem && !stuck) {
      const [next, ...rest] = queue;
      queue = rest;
      void send(next); // the field keeps what is being typed
    }
  });

  /** The commands of the Claude project in the work folder and the saved prompts, for the « / » list. */
  async function refreshCommands(): Promise<void> {
    await api<{ commands: { name: string; description: string }[] }>("GET", "/project-commands").then((answer) => (projectCommands = answer.commands), () => undefined);
  }

  // What the « / » commands read and change of this screen (lib/slash_run.ts).
  const slashContext: SlashContext = {
    get commandNotice() { return commandNotice; }, set commandNotice(value) { commandNotice = value; },
    commandRunning: false,
    get showHelp() { return showHelp; }, set showHelp(value) { showHelp = value; },
    get draft() { return draft; }, set draft(value) { draft = value; },
    get toolsOpen() { return toolsOpen; }, set toolsOpen(value) { toolsOpen = value; },
    get titleDraft() { return titleDraft; }, set titleDraft(value) { titleDraft = value; },
    get renaming() { return renaming; }, set renaming(value) { renaming = value; },
    get models() { return modelList.models; }, set models(value) { modelList.models = value; },
    get changesTick() { return changesTick; }, set changesTick(value) { changesTick = value; },
    get conversation() { return conversation; }, get where() { return where; }, get busy() { return busy; },
    get meterContext() { return meterContext; }, get meterSpeed() { return meterSpeed; },
    guarded, send, startNew, stop, regenerate, startRename, saveRename, togglePin, remove, reloadConversation, changeOptions,
    onchanged: () => onchanged(),
    refreshCommands,
  };

  $effect(() => {
    if (renaming) titleBox?.focus();
  });

  const follow = createFollow({ pieces: () => [items, shownLive, shownPending, watching.rejoined], conversationId: () => conversation?.id ?? "", pending: () => shownPending, empty: () => items.length === 0 && !shownPending && !shownLive && !watching.rejoined });

  onMount(() => {
    const onNew = (): void => startNew(); // « New conversation » of the Ctrl+K palette while the Chat is open
    addEventListener("lutin-new-conversation", onNew);
    addEventListener("lutin-projects", loadProjects);
    loadProjects();
    const onModels = (): void => {
      void modelList.loadModels(); // a model chosen from the Ctrl+K palette
      placeRead = settlePlace(conversation?.id ?? null);
    };
    addEventListener("lutin-models-changed", onModels);
    const onHidden = (): void => {
      if (document.visibilityState === "hidden") keepField(); // a reload, or a phone that closes the tab: what is being written is there again
    };
    document.addEventListener("visibilitychange", onHidden);
    const unsaved = holdsUnsaved(() => uploading(attached.list) || (temporary && (!!draft.trim() || items.length > 0))); // what the tab does not keep
    addEventListener("pagehide", keepField);
    addEventListener("pagehide", discardTemporary); // the tab is closed or reloaded: a temporary chat goes with it
    void refreshCommands();
    void guarded(async () => {
      await Promise.all([listing.loadList(), modelList.loadModels()]);
      options = await newConversationOptions();
    });
    const named = conversationOf(location.hash);
    if (named) void open(named);
    else {
      changeField("");
      placeRead = settlePlace(null);
    }
    // The browser's Back and Forward buttons (or a link to a conversation) change the address: the page shows the conversation it names.
    const onHash = (): void => {
      const wanted = conversationOf(location.hash);
      if (wanted && wanted !== conversation?.id) void open(wanted);
    };
    addEventListener("hashchange", onHash);
    const marks = seenInterval(() => void modelList.readLoaded(), 5000);
    return () => {
      keepField();
      gone = true;
      opening.begin(); // a conversation still being read does not take the field kept for it
      document.removeEventListener("visibilitychange", onHidden);
      unsaved();
      removeEventListener("pagehide", keepField);
      removeEventListener("lutin-new-conversation", onNew);
      removeEventListener("lutin-projects", loadProjects);
      removeEventListener("lutin-models-changed", onModels);
      removeEventListener("pagehide", discardTemporary);
      discardTemporary(); // another screen: the chat is closed
      removeEventListener("hashchange", onHash);
      watching.stopWatching();
      clearInterval(marks);
      listing.dispose();
    };
  });
</script>


<div class="chat" class:list-open={listOpen} class:beside={!!creation || !!source} style:--chat-list={widthCss("list", "var(--list-width)")}>
  <ConversationList conversations={listing.conversations} listState={listing.state} found={listing.found} searchFailed={listing.searchFailed} {hosts} bind:query={listing.query} conversationId={conversation?.id ?? null} {where} activeNow={listing.activeNow} waitingNow={listing.waitingNow} seen={listing.seen} {busy} readOnly={!!status?.access.read_only} onnew={startNew} ontemporary={startTemporary} onclose={() => (listOpen = false)} onsearch={listing.onSearch} onopen={open} onremove={remove}
    {projects} onrename={(entry, title) => void change(entry.id, { title })} onpin={(entry) => void change(entry.id, { pinned: !entry.pinned })} onduplicate={(entry) => void duplicate(entry.id)} onmove={(entry, project) => void move(entry.id, project)} onexport={(entry, format) => void exportAs(entry.id, format)} />

  <section class="main" class:split={!!creation || !!source} style:--beside={creation ? widthCss("creation", "min(46rem, 56vw)") : widthCss("side", "30rem")}>
    <Splitter panel="list" edge="right" beside label={t("layout.list")} />
    <ChatHeader {conversation} {where} {busy} {renaming} bind:titleDraft bind:titleBox bind:toolsOpen {hostName} readOnly={!!status?.access.read_only} online={online?.name ?? ""} inMemory={modelList.inMemory} modelSize={modelList.models?.models.find((item) => item.name === modelList.models?.current)?.size_bytes ?? null} model={options?.style?.model || (modelList.models?.current ?? "")} onopenlist={() => (listOpen = true)} onstartrename={startRename} onsaverename={saveRename} ontitlekey={onTitleKey} ontogglepin={togglePin} />
    {#if temporary}
      <p class="temporary-banner" role="status" data-testid="temporary-banner"><strong>{t("temporary.title")}</strong> {t("temporary.banner")}</p>
    {/if}
    {#if mission}
      <p class="mission-banner" role="status">{t("tools.mission", mission.name, t(("missions.state." + mission.state) as "missions.state.running"))} <a href="#/agents">{t("tools.mission_open")}</a></p>
    {/if}

    <ChatThread {status} {items} {shownPending} shownLive={shownLive ?? watching.rejoined} {busy} {where} conversationId={conversation?.id ?? ""} inMemory={modelList.inMemory} {follow} {starting} {modelNotice} elsewhereNotice={watching.elsewhere && !watching.waitingCards.length ? elsewhereNotice(watching.turn, watching.rejoined !== null) : null} otherAnswer={live !== null && !liveHere && liveAt ? otherAnswer(liveAt) : null} {waiting} {verifying} onstartengine={startEngine} onpick={(text) => (propose(text), box?.focus())} onedit={startEdit} onregenerate={() => regenerate()} oncontinue={() => void send("", online, null, true)} onoffer={takeOffer} oncorrect={correctAnswer} onversion={showVersion} redo={redoOnline} redoFrom={(upto) => onlineLines((by) => void redoInBranch(upto, by))} {beside} advice={unanswered ? null : advice} onadvice={takeAdvice} onprepare={prepare} onrewind={askRewind} online={!!online} code={!!projects?.projects.find((entry) => entry.id === projectNow)?.code} onresearch={() => { deep = true; box?.focus(); }} onpin={pinMessage} onverify={verifyAnswer} onsource={openSource} oncreation={openCreation} {creation} onbeside={(kind, language, text) => void openBeside(kind, language, text)} onfork={forkConversation} onproduced={reloadConversation} after={research && conversation && !where ? researchCard : undefined} />
    {#snippet researchCard()}{#if research}<ResearchCard bind:research readOnly={!!status?.access.read_only} ondone={(made) => void researched(made)} />{/if}{/snippet}

    <div class="dock">
      <div class="over">
        {#if problem && problem === trouble?.message}<EngineFailureCard message={problem} failure={trouble.failure} onclose={() => (problem = "")} onretry={!busy && !where && !status?.access.read_only ? () => regenerate(null) : undefined} />{:else if problem}<p class="problem" role="alert"><span>{problem}</span><CloseNote what={t("dock.problem")} onclose={() => (problem = "")} /></p>{/if}
        {#if unanswered && !busy && !where && !status?.access.read_only}
          {#if unanswered === "here" ? advice : localModel && place?.mode !== "online_only"}<OnlineAdvice {advice} local={localModel} onadvice={takeAdvice} onprepare={prepare} />{/if}
        {/if}
        {#if preparing && conversation && !busy && !where}
          {#key conversation.id}
            <BriefCard conversation={conversation.id} providers={offered(modelList.online)} first={preparing} onsend={(choice) => ((preparing = null), regenerate(choice))} onclose={() => (preparing = null)} />
          {/key}
        {/if}
        {#if refusal}
          {#key refusal}
            <ConsentCard {refusal} canStay={!!refusal.asked && place?.mode !== "online_only" && !!modelList.choices && modelList.choices.local.length + modelList.choices.groups.length > 0} onresend={() => regenerate(refusal?.asked ?? null)} onstay={() => (chooseOnline(null), regenerate(null))} onclose={() => (refusal = null)} />
          {/key}
        {/if}
        <DockCards {verify} {shownLive} elsewhere={watching.elsewhere} waitingCards={watching.waitingCards} {where} {draft} onclose={() => (verify = null)} onanswer={answerApproval} />
        {#if status?.access.read_only}
          <!-- a device paired without the write right (SECURITY-017): it follows, it sends nothing -->
          <ReadOnlyHelp text={t("chat.read_only")} />
        {:else}
          {#if conversation && !where}
            <MemoryWaiting tick={changesTick} conversation={conversation.id} />
            <!-- keyed: what one of these panels was showing or saying of a conversation does not stay over the next one -->
            {#key conversation.id}
              <FormCard conversation={conversation.id} tick={changesTick} waiting={busy} onanswered={sendAnswers} />
              <PlanCard conversation={conversation.id} tick={changesTick} waiting={busy} onapproved={carryOutPlan} onmore={() => openTools("follow")} ongoon={busy ? undefined : () => void send(t("splan.go_on_message"))} />
              <Changes conversation={conversation.id} tick={changesTick} canOpen={!!status?.can_open_files} onundone={reloadConversation} />
            {/key}
          {/if}
          {#if celebrating}<FirstAnswer onclose={() => (celebrating = false)} />{/if}
          {#if options}<OptionNotes {options} conversation={conversation?.id ?? ""} />{/if}
          {#if deep && !where}<DeepNote bind:depth offline={!!status?.offline || options?.web === false} />{/if}
          {#if !where && !online && placeNote(place)}<PlaceNote why={placeNote(place) as Exclude<PlaceView["why"], "">} nowhere={place?.first === "nowhere"} conversation={conversation?.id ?? ""} />{/if}
          <ComposerPanels {editing} suggested={slash.list} marked={slash.at} {projectCommands} bind:showHelp bind:commandNotice bind:queue elsewhere={live !== null && !liveHere} oncancel={cancelEdit} onpick={suggest} />
        {/if}
      </div>
      {#if !status?.access.read_only}
        <Composer attachments={attached.list} {busy} {where} bind:draft bind:box {meterContext} {meterSpeed} {meterCached} onsubmit={onSubmit} ondrop={attached.onDrop} onkeydown={onKey} onpaste={attached.onPaste} onadd={attached.addFiles} onremove={attached.remove} onstop={stop} oncommands={showCommands} option={slash.list.length ? "slash-" + slash.at : ""} answering={whoAnswers} conversation={where + "/" + (conversation?.id ?? conversationOf(location.hash) ?? "")}>
          {#snippet controls()}
            {#if options}
              <ModeChoice {options} models={modelList.choices?.local ?? []} online={!!online} styled={!where} onchange={changeOptions} />
              <ToolsChoice {options} offline={!!status?.offline} project={projectNow} onchange={changeOptions} />
            {/if}
            {#if !where && !research && editing === null}<DeepSwitch bind:on={deep} disabled={busy} />{/if}
            {#if !where && !deep && otherPlace(online, place, localModel)}<OtherPlace to={otherPlace(online, place, localModel) as "online" | "here"} model={online ? localModel : (place?.online?.model ?? "")} bind:on={once} disabled={busy} />{/if}
            {#if !where}<ModelChoice choices={modelList.choices} unread={modelList.failed} automatic={!!modelList.models?.automatic} localByUse={modelList.localByUse} loaded={!!modelList.inMemory?.loaded} engineStopped={!!status && !status.engine.running} disabled={busy} {options} online={offered(modelList.online)} onlineNow={online} budget={modelList.online?.budget ?? null} {place} onchoose={chooseModel} onplace={(patch) => void (placeRead = choosePlace(patch))} onchange={changeOptions} />{/if}
          {/snippet}
        </Composer>
      {/if}
    </div>
    {#if toolsOpen && conversation && !where}
      {#key conversation.id}<ConversationTools bind:part={toolsPart} tick={changesTick} temporary={!!conversation.temporary} conversation={conversation.id} title={conversation.title || t("chat.untitled")} messages={conversation.messages} canConfigure={may()} canChange={!status?.access.read_only} onchanged={filesChanged} onclose={closeTools} />{/key}
    {/if}
    {#if comparing && conversation}
      {#key comparing.times}<SecondAnswer conversation={conversation.id} model={comparing.model} request={comparing.request} onchanged={reloadConversation} onclose={closeComparison} />{/key}
    {/if}
    {#if creation && conversation}
      {#await loadCreationPanel() then { default: CreationPanel }}
        {#key creation}<CreationPanel id={creation} stamp={creationStamp} onask={askAbout} onwriting={() => (writingIn = creation)} onclose={() => (creation = writingIn = "")} />{/key}
      {:catch}
        <ReloadNotice message={t("page.not_loaded")} />
      {/await}
    {/if}
    {#if source && conversation}
      {#key source.id + ":" + (source.from ?? "") + ":" + (source.to ?? "")}
        <SourcePanel {source} conversation={conversation.id} onclose={closeSource} />
      {/key}
    {/if}
  </section>
</div>

{#if rewinding && conversation}<RewindConversation conversation={conversation.id} index={rewinding.index} ondone={rewound} oncancel={() => (rewinding = null)} />{/if}
{#if deleting}
  <DeleteConversation entry={deleting} oncancel={() => (deleting = null)} onconfirm={(trash) => erase(deleting!, "", trash)} />
{/if}

<style>
  .chat {
    display: grid;
    grid-template-columns: var(--chat-list) minmax(0, 1fr);
    flex: 1;
    min-height: 0;
  }

  .main {
    display: flex;
    flex-direction: column;
    min-width: 0;
    min-height: 0;
    position: relative; /* the panel of a source opens over its right side */
  }

  .dock {
    display: flex;
    flex-direction: column;
    width: 100%;
    max-width: var(--chat-width);
    max-height: max(70%, min(85%, 29rem)); /* on a low screen, a question and the field together, whole */
    min-height: 0; /* never past the bottom of a phone */
    margin: 0 auto;
    padding: 0 var(--space-4) var(--space-3);
    position: relative; /* the texts hidden for the eyes inside are placed here, never by <main> (which would scroll too) */
  }

  /* What stands over the field may be taller than its room: it alone scrolls, the field stays whole under it. */
  .over {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    min-height: 0;
    margin: 0 calc(-1 * var(--space-4)); /* room for the ring of what has the focus */
    padding: var(--space-2) var(--space-4) 0;
    position: relative;
    overflow-y: auto;
  }

  .over:has(> :global(*)) {
    padding-bottom: var(--space-2);
  }

  .dock > :global(.composer) {
    flex: none;
  }

  /* One thing at a time over the field: a question to answer first, then the changed files, then what is only good to know. */
  .over:has(> :global(:is(.approval, .form, .plan, .consent, .brief))) > :global(:is(.changes, .memory-waiting, .first-answer)),
  .over:has(> :global(.changes)) > :global(:is(.memory-waiting, .first-answer)),
  .over:has(> :global(.memory-waiting)) > :global(.first-answer) {
    display: none;
  }

  .problem {
    display: flex;
    flex: none;
    align-items: center;
    gap: var(--space-2);
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-danger);
    border-radius: var(--radius-md);
    background: var(--color-danger-soft);
  }

  /* What is opened beside takes its place where both fit: the thread and the field stay whole. Elsewhere it covers them. */
  @media (min-width: 1100px) {
    .main.split {
      padding-right: min(var(--beside), 70%);
    }
  }

  /* Three columns need a large screen: on an ordinary one the list gives its place to what is opened beside. Its button brings it back. */
  @media (min-width: 1100px) and (max-width: 1700px) {
    .chat.beside:not(.list-open) {
      grid-template-columns: minmax(0, 1fr);
    }

    .chat.beside:not(.list-open) > :global(.list),
    .chat.beside:not(.list-open) .main > :global(.splitter) {
      display: none;
    }

    .chat.beside:not(.list-open) :global(.open-list) {
      display: inline-flex;
    }
  }

  /* Narrow screens: the list of conversations covers the screen when asked, and is hidden otherwise. */
  @media (max-width: 900px) {
    .chat {
      grid-template-columns: minmax(0, 1fr);
    }

    .chat > :global(.list) {
      display: none;
      border-right: 0;
    }

    .chat.list-open > :global(.list) {
      display: flex;
    }

    .chat.list-open .main {
      display: none;
    }

    .dock {
      max-height: 85%; /* a question and the field together, whole */
    }
  }

  .temporary-banner {
    margin: 0;
    padding: var(--space-2) var(--space-4);
    background: var(--color-warning-soft, var(--color-accent-soft));
    color: var(--color-text);
    font-size: var(--text-sm);
  }

  .mission-banner {
    margin: 0;
    padding: var(--space-2) var(--space-4);
    background: var(--color-accent-soft);
    color: var(--color-accent-text);
    font-size: var(--text-sm);
  }
</style>
