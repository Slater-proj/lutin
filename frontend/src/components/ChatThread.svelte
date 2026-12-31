<script lang="ts">
  // The thread of the open conversation: the engine banner, the welcome of an empty conversation or the messages, and the button that goes to the end.
  import type { ComponentProps, Snippet } from "svelte";
  import CloseNote from "./CloseNote.svelte";
  import ChatWelcome from "./ChatWelcome.svelte";
  import Thread from "./Thread.svelte";
  import ToBottom from "./ToBottom.svelte";
  import { closeNote, isClosed } from "../lib/dock_notes.svelte";
  import type { createFollow } from "../lib/chat_follow.svelte";
  import { quoted, t, type MessageKey } from "../lib/messages";
  import type { InMemory, Status } from "../lib/types";
  import type { WaitingFor } from "../lib/waiting_for";

  let {
    status,
    items,
    shownPending,
    shownLive,
    busy,
    where,
    conversationId,
    inMemory,
    follow,
    starting,
    modelNotice,
    elsewhereNotice,
    otherAnswer,
    waiting = null,
    verifying = false,
    onstartengine,
    onpick,
    onedit,
    onregenerate,
    oncontinue,
    onoffer,
    oncorrect,
    onversion,
    redo = [],
    redoFrom,
    beside = [],
    advice = null,
    onadvice,
    onprepare,
    onrewind,
    online = false,
    code = false,
    onresearch,
    onpin,
    onverify,
    onsource,
    oncreation,
    creation = "",
    onbeside,
    onfork,
    onproduced,
    after,
  }: {
    status: Status | null;
    items: ComponentProps<typeof Thread>["items"];
    shownPending: ComponentProps<typeof Thread>["pending"];
    shownLive: ComponentProps<typeof Thread>["live"];
    busy: boolean;
    where: string; // the machine that holds the conversation: "" for this one
    code?: boolean; // the conversation works in a folder of code
    onresearch?: () => void; // the next message becomes a deep research
    conversationId: string; // "" before the first message
    inMemory: InMemory | null;
    follow: ReturnType<typeof createFollow>;
    starting: boolean; // the engine asked to start from the banner
    modelNotice: string; // the engine runs but the model to use is not there (none installed, or the chosen one is not): said before a message is typed
    elsewhereNotice: MessageKey | null; // an answer is written by another page of this conversation
    otherAnswer: { title: string; onopen: () => void } | null; // the answer being written belongs to another conversation: which one, and the way there
    waiting?: WaitingFor | null; // what holds the engine while the answer being written has nothing to show yet
    verifying?: boolean;
    onstartengine: () => Promise<void>;
    onpick: (text: string) => void;
    onedit: ComponentProps<typeof Thread>["onedit"];
    onregenerate: ComponentProps<typeof Thread>["onregenerate"];
    oncontinue?: ComponentProps<typeof Thread>["oncontinue"];
    onoffer?: ComponentProps<typeof Thread>["onoffer"];
    oncorrect?: ComponentProps<typeof Thread>["oncorrect"];
    onversion?: ComponentProps<typeof Thread>["onversion"];
    redo?: ComponentProps<typeof Thread>["redo"];
    redoFrom?: ComponentProps<typeof Thread>["redoFrom"];
    beside?: ComponentProps<typeof Thread>["beside"];
    advice?: ComponentProps<typeof Thread>["advice"];
    onadvice?: ComponentProps<typeof Thread>["onadvice"];
    onprepare?: ComponentProps<typeof Thread>["onprepare"];
    onrewind?: ComponentProps<typeof Thread>["onrewind"];
    online?: boolean; // an online model answers this conversation: the engine of this machine may be stopped
    onpin: ComponentProps<typeof Thread>["onpin"];
    onverify: ComponentProps<typeof Thread>["onverify"];
    onsource?: ComponentProps<typeof Thread>["onsource"]; // a source cited: shown beside (a conversation of this machine only)
    oncreation?: ComponentProps<typeof Thread>["oncreation"]; // the same for what it made
    creation?: string;
    onbeside?: ComponentProps<typeof Thread>["onbeside"];
    onfork: ComponentProps<typeof Thread>["onfork"];
    onproduced: () => Promise<void>;
    after?: Snippet; // what goes on at the end of the thread, beside the answers: a deep research
  } = $props();
</script>

<div class="thread-area">
<div class="scroll" class:welcoming={items.length === 0 && !shownPending && !shownLive && !after} bind:this={follow.scroller} onscroll={follow.onThreadScroll}>
  {#if status && !status.engine.running && !online}
    <p class="banner">{t("chat.engine_stopped", status.engine.name)}
      {#if status.access.can_configure}<button type="button" class="link" disabled={starting} onclick={onstartengine}>{starting ? t("chat.engine_starting") : t("chat.engine_start", status.engine.name)}</button>{/if}
      <a href="#/machines/health">{t("chat.engine_check")}</a></p>
  {/if}
  {#if modelNotice && !isClosed("", "model", modelNotice)}
    <p class="banner line"><span>{modelNotice} <a href="#/models">{t("chat.model_get")}</a></span><CloseNote what={t("dock.model")} onclose={() => closeNote("", "model", modelNotice)} /></p>
  {/if}
  {#if items.length === 0 && !shownPending && !shownLive}
    {#if !after}<ChatWelcome {onpick} {online} {code} onresearch={where || status?.access.read_only ? undefined : onresearch} />{/if}
  {:else}
    <Thread {items} pending={shownPending} live={shownLive} onedit={busy || status?.access.read_only ? undefined : onedit} onregenerate={busy || status?.access.read_only ? undefined : onregenerate} onask={where || status?.access.read_only ? undefined : onpick} oncontinue={busy || where || status?.access.read_only ? undefined : oncontinue} onoffer={busy || where || status?.access.read_only ? undefined : onoffer} oncorrect={busy || where || status?.access.read_only ? undefined : oncorrect} onversion={busy || where || status?.access.read_only ? undefined : onversion} redo={busy || where || status?.access.read_only ? [] : redo} redoFrom={busy || where || status?.access.read_only ? undefined : redoFrom} beside={busy || where || status?.access.read_only || !status?.engine.running ? [] : beside} {advice} onadvice={busy || where || status?.access.read_only ? undefined : onadvice} {onprepare} onrewind={busy || where || status?.access.read_only ? undefined : onrewind}
      onpin={busy || where || status?.access.read_only ? undefined : onpin} onverify={status?.offline || status?.access.read_only ? undefined : onverify} onsource={where ? undefined : onsource} oncreation={where ? undefined : oncreation} {creation} onbeside={where || status?.access.read_only ? undefined : onbeside} onfork={busy || where || status?.access.read_only ? undefined : onfork} machine={where} conversation={conversationId}
      canOpen={!where && !!status?.can_open_files} canDelete={!where && !!status?.access.can_configure} {onproduced} modelLoaded={inMemory?.known ? inMemory.loaded : null} {waiting} {verifying} />
    {#if elsewhereNotice}<p class="elsewhere" role="status">{t(elsewhereNotice)}</p>{/if}
    {#if otherAnswer}<p class="elsewhere" role="status">{t("chat.answer_in_other", quoted(otherAnswer.title))} <button type="button" class="link" onclick={otherAnswer.onopen}>{t("chat.answer_in_other_see")}</button></p>{/if}
  {/if}
  {@render after?.()}
</div>
{#if !follow.following && (items.length || shownLive)}
  <ToBottom writing={busy} onclick={follow.toBottom} />
{/if}
</div>

<style>
  .link {
    min-height: 2rem;
    padding: 0 var(--space-2);
    border: 0;
    background: transparent;
    color: var(--color-accent-text);
    font-weight: 650;
    text-decoration: underline;
    cursor: pointer;
  }

  .thread-area {
    position: relative;
    display: flex;
    flex: 1;
    flex-direction: column;
    min-height: 0;
  }

  .scroll {
    flex: 1;
    min-height: 0;
    position: relative; /* the texts hidden for the eyes inside are placed here and scroll with it, never by <main> (which would scroll too) */
    overflow-y: auto;
    scrollbar-width: thin;
  }

  /* The welcome fills what the banner above it leaves: no scroll bar for nothing. */
  .scroll.welcoming {
    display: flex;
    flex-direction: column;
  }

  .banner {
    width: calc(100% - 2 * var(--space-4)); /* never against the edge of a phone */
    max-width: var(--chat-width);
    margin: var(--space-3) auto 0;
    padding: var(--space-2) var(--space-3);
    border-radius: var(--radius-md);
    background: var(--color-warning-soft);
    font-size: var(--text-sm);
  }

  .banner.line {
    display: flex;
    align-items: center;
    gap: var(--space-2);
  }

  /* In the column of the messages. */
  .elsewhere {
    width: calc(100% - 2 * var(--space-4));
    max-width: calc(var(--chat-width) - 2 * var(--space-4));
    margin: var(--space-3) auto;
    padding: var(--space-2) var(--space-3);
    border-radius: var(--radius-md);
    background: var(--color-accent-soft);
    color: var(--color-accent-text);
    font-size: var(--text-sm);
  }
</style>
