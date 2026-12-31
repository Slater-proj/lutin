<script lang="ts" module>
  // The answers being rewritten by the person, by conversation: what was typed is there again after another conversation or another screen.
  const corrections = $state<Record<string, { index: number; text: string; before: string }>>({}); // `index` among the stored messages
</script>

<script lang="ts">
  import EngineFailureCard from "./EngineFailureCard.svelte";
  import { tick, untrack } from "svelte";
  import { formatMoment } from "../lib/format";
  import Code from "./Code.svelte";
  import Diff from "./Diff.svelte";
  import { toolAbout, toolLabel } from "../lib/tool_labels";
  import LutinFace from "./LutinFace.svelte";
  import { answerMood } from "../lib/lutin_mood";
  // The messages of a conversation: what is stored, then the message just sent and the answer being written.
  import { language, t, typeset } from "../lib/messages";
  import Icon from "./Icon.svelte";
  import Markdown from "./Markdown.svelte";
  import Produced from "./Produced.svelte";
  import ReadAloud from "./ReadAloud.svelte";
  import { stopReading } from "../lib/reader.svelte";
  import ConnectorSuggestion from "./ConnectorSuggestion.svelte";
  import { suggestionOf } from "../lib/suggestion";
  import { attachmentUrl, imageUrl, shownUrl } from "../lib/place";
  import { aboveCorrection } from "../lib/turn";
  import type { Block, Item, LiveTurn, Sent } from "../lib/turn";
  import { copyText } from "../lib/clipboard";
  import { forkPoint } from "../lib/fork";
  import type { WaitingFor } from "../lib/waiting_for";
  import Menu, { type MenuLine } from "./Menu.svelte";
  import OnlineAdvice from "./OnlineAdvice.svelte";
  import type { Advice } from "../lib/online";
  import Offers from "./Offers.svelte";
  import type { Offer } from "../lib/offers";
  import ToolCheck from "./ToolCheck.svelte";
  import { sourcesOfAnswer, toolChips, webRef, type SourceRef } from "../lib/sources";
  import CreationCard from "./CreationCard.svelte";
  import { filesOf } from "../lib/named_files";
  import { api, ApiError } from "../lib/api";
  import { conversationPath } from "../lib/place";
  import { argumentLines, askedForm } from "../lib/readable";
  import { kindOfCode, madeBy, type CreationKind } from "../lib/creations";
  import SourceChips from "./SourceChips.svelte";
  import WebSources from "./WebSources.svelte";
  import { webSources } from "../lib/web_sources";
  import { sendAddress, type SentTo } from "../lib/outbound";

  // `machine`: the paired machine that holds the conversation ("" for this one): its images and documents are read from it.
  // `onregenerate`: answer again from the last request (shown on the last answer only, when nothing runs).
  // `conversation`, `canOpen`, `canDelete`, `onproduced`: what a tool produced, opened or deleted from the thread (components/Produced.svelte).
  // `onsource`: a chip of a cited source was chosen: the exact passage opens beside the conversation (components/SourcePanel.svelte).
  let { items, pending, live, onedit, onregenerate, oncontinue, onoffer, oncorrect, onversion, onask, redo = [], redoFrom, beside = [], advice = null, onadvice, onprepare, onrewind, onpin, onverify, onfork, onsource, oncreation, creation = "", onbeside, machine = "", conversation = "", canOpen = false, canDelete = false, onproduced, modelLoaded = null, waiting = null, verifying = false }: {
    items: Item[];
    pending: ({ text: string } & Sent) | null;
    live: LiveTurn | null;
    modelLoaded?: boolean | null; // the model of the answer being written is in memory (null: not known): its face sleeps while it is loaded
    onedit?: (item: Extract<Item, { role: "user" }>) => void;
    onregenerate?: () => void;
    oncontinue?: (() => void) | undefined; // the last answer has no end: go on from its last word
    onoffer?: ((offer: Offer) => Promise<boolean>) | undefined; // a setting proposed under the last answer is accepted; true once it is changed
    oncorrect?: ((index: number, text: string) => Promise<boolean>) | undefined; // the person rewrites an answer; true once kept
    onask?: ((text: string) => void) | undefined; // the start of a request about something made here
    onversion?: ((index: number, at: number) => void) | undefined; // another version of a request and of what followed it
    advice?: Advice | null; // an online model may do the last answer better: said in one line under it
    onadvice?: (taken: boolean) => void;
    onrewind?: ((index: number) => void) | undefined; // back to before this request, files included
    onprepare?: (() => void) | undefined; // write the request first, for an online model that will see nothing else
    beside?: readonly MenuLine[]; // the other models of this machine that can answer it too, shown beside; none: nothing is offered
    redo?: readonly MenuLine[]; // the online models that can answer the last request again; none: nothing is offered
    redoFrom?: ((upto: number) => readonly MenuLine[]) | undefined; // the same for an earlier answer: asked in a branch, so that what follows stays
    onpin?: (index: number, pinned: boolean) => void; // a request pinned: always in front of the model
    onfork?: (upto: number | null) => void; // « Branch »: a new conversation that starts as this one, up to the end of this answer
    onverify?: (question: string) => void; // « Verify »: the raw web results for the question that this answer answers
    verifying?: boolean; // a « Verify » is being searched: the buttons wait for it
    onsource?: (source: SourceRef) => void;
    /** A creation of the conversation (ADR 0062): opened beside; `creation` is the one that is open. */
    oncreation?: (id: string) => void;
    creation?: string;
    /** A long answer or a code block becomes a creation, opened beside. */
    onbeside?: (kind: CreationKind, language: string, text: string) => void;
    machine?: string;
    conversation?: string;
    canOpen?: boolean;
    canDelete?: boolean;
    onproduced?: (kind: "media" | "files", id: string) => void;
    waiting?: WaitingFor | null; // what holds the engine while this answer has nothing to show yet (another answer, a task, a mission)
  } = $props();
  let copied = $state(-1);
  const correcting = $derived(corrections[conversation] ?? null);
  let saving = $state(false);

  function correct(item: Extract<Item, { role: "assistant" }>): void {
    if (item.written === undefined) return;
    const text = (item.blocks.filter((block) => block.kind === "text").at(-1) as { text: string }).text;
    corrections[conversation] = { index: item.written, text, before: text };
    void tick().then(() => list?.querySelector<HTMLElement>(".correct textarea")?.focus());
  }

  async function keepCorrection(event: SubmitEvent): Promise<void> {
    event.preventDefault();
    if (!correcting || !oncorrect || saving) return;
    const id = conversation; // another one may be open once it is kept
    saving = true;
    if (await oncorrect(correcting.index, correcting.text)) delete corrections[id];
    saving = false;
  }

  $effect(() => {
    void [conversation, machine];
    return stopReading; // what was read belongs to the conversation that is left
  });

  // Only the end of a long conversation is drawn; what is older comes by itself when one goes up to it, or with the button at the top. Drawn whole, 2,000 messages
  // froze the page for seconds. What is drawn is never taken away while the conversation is open: the reader may be on it.
  const DRAWN = 60;
  const STEP = 20;
  let list = $state<HTMLElement | null>(null);
  let first = $state(untrack(() => Math.max(0, items.length - DRAWN)));
  let known = untrack(() => ({ conversation, length: items.length }));
  $effect.pre(() => {
    const now = { conversation, length: items.length };
    untrack(() => {
      const end = Math.max(0, now.length - DRAWN);
      if (now.conversation !== known.conversation || known.length === 0) first = end;
      else if (now.length < known.length) first = Math.min(first, end);
      known = now;
    });
  });

  async function drawOlder(scroller: Element | null): Promise<void> {
    const before = scroller ? { height: scroller.scrollHeight, top: scroller.scrollTop } : null;
    const asked = document.activeElement?.closest(".older") ?? null;
    first = Math.max(0, first - STEP);
    await tick();
    if (asked && !asked.isConnected) list?.focus({ preventScroll: true }); // the button left with the last of them
    // the browser keeps what one reads in its place, except at the very top, and except those that do not know how (Safari)
    if (!scroller || !before || (before.top > 0 && CSS.supports("overflow-anchor", "auto"))) return;
    scroller.scrollTop = before.top + scroller.scrollHeight - before.height;
  }

  /** Older messages come before one reaches them: a screen and a half ahead. Watched anew after each batch (`_from`), as one that stays in sight says nothing. */
  function ahead(row: HTMLElement, _from: number): { update: () => void; destroy: () => void } {
    const scroller = row.closest(".scroll");
    const watcher = new IntersectionObserver((seen) => seen.some((one) => one.isIntersecting) && void drawOlder(scroller), { root: scroller, rootMargin: "150% 0px 0px 0px" });
    watcher.observe(row);
    const update = (): void => {
      watcher.unobserve(row);
      watcher.observe(row);
    };
    return { update, destroy: () => watcher.disconnect() };
  }

  /** The text of an answer, without its thinking and its tools: what « Copy » puts on the clipboard. */
  const LONG = 1500; // characters: an answer one may want to keep and work on
  function answerText(blocks: Block[]): string {
    return blocks.filter((block) => block.kind === "text").map((block) => (block as { text: string }).text).join("\n\n").trim();
  }

  async function copy(blocks: Block[], index: number): Promise<void> {
    await copyText(answerText(blocks));
    copied = index;
    setTimeout(() => (copied = copied === index ? -1 : copied), 2000);
  }

  // The files the tools of this conversation read or wrote: named in an answer, they open from it.
  const files = $derived(filesOf([...items.flatMap((item) => (item.role === "assistant" ? item.blocks : [])), ...(live?.blocks ?? [])]));
  let notOpened = $state("");
  let forget: ReturnType<typeof setTimeout> | undefined;

  async function openNamed(path: string): Promise<void> {
    notOpened = "";
    clearTimeout(forget);
    try {
      await api("POST", `${conversationPath(machine, conversation)}/open-named`, { path });
    } catch (cause) {
      notOpened = cause instanceof ApiError && cause.message ? cause.message : t("error.generic", String(cause));
      forget = setTimeout(() => (notOpened = ""), 8000);
    }
  }

  const lastAnswer = $derived(items.map((item) => item.role).lastIndexOf("assistant"));
  const when = (at: string | undefined): string => (at ? formatMoment(at, language()) : "");

  /** The request an answer answers: the user item just before it. */
  /** What is done less often with an answer: behind one button, so that the row under every answer stays short. */
  function othersOf(item: Extract<Item, { role: "assistant" }>, index: number): MenuLine[] {
    const still = !pending && !live;
    const lines: MenuLine[] = [];
    if (onverify && questionOf(index)) lines.push({ label: t("thread.verify"), icon: "search", hint: t("thread.verify_hint"), disabled: verifying, onselect: () => onverify(questionOf(index)) });
    if (oncorrect && item.written !== undefined && !correcting && still) lines.push({ label: t("thread.correct"), icon: "pencil", hint: t("thread.correct_help"), onselect: () => correct(item) });
    if (onfork && still) lines.push({ label: t("thread.fork"), icon: "git", hint: t("thread.fork_hint"), onselect: () => onfork(forkPoint(items, index)) });
    if (beside.length && index === lastAnswer && still) lines.push(...(lines.length ? [{ separator: true } as const] : []), { heading: t("second.menu_label") }, ...beside);
    return lines;
  }

  function questionOf(index: number): string {
    for (let i = index - 1; i >= 0; i -= 1) {
      const item = items[i];
      if (item.role === "user") return item.text;
    }
    return "";
  }

  /** What was written and read before an answer, its day and today: the figures in it are not news of the model. */
  function saidBefore(index: number): string {
    const said = items.slice(0, index).map((item) => (item.role === "user" ? item.text : item.blocks.map((block) => (block.kind === "text" ? block.text : block.kind === "tool" ? (block.result ?? "") : "")).join(" ")));
    return [...said, items[index]?.at ?? "", new Date().toLocaleDateString("sv")].join(" "); // "sv": 2026-12-25
  }
</script>

{#snippet sentView(sent: Sent)}
  {#if sent.images.length}
    <div class="sent">
      {#each sent.images as id (id)}<img src={imageUrl(machine, id)} alt={t("chat.image_sent")} loading="lazy" />{/each}
    </div>
  {/if}
  {#if sent.files.length}
    <ul class="files">
      {#each sent.files as file, index (index)}<li><Icon name="file" size={16} /><a href={attachmentUrl(machine, file.id, file.name)} download={file.name}>{t("chat.file_sent", file.name)}</a></li>{/each}
    </ul>
  {/if}
{/snippet}

{#snippet chips(refs: SourceRef[])}
  {#if onsource}<SourceChips {refs} onopen={onsource} />{/if}
{/snippet}

<!-- An answer that does not come from this machine says so, and leads to exactly what was sent. -->
{#snippet went(sent: SentTo)}
  <p class="went"><Icon name={sent.place === "internet" ? "cloud" : "machines"} size={16} /><span>{t("thread.answered_by", sent.service || sent.host, t(`journal.place.${sent.place}`))}</span> <a href={sendAddress(sent.id)}>{t("thread.what_left")}</a></p>
{/snippet}

<!-- `writing`: the answer being written, watched by the person: what arrives shows it (a block fades in, a check draws itself). -->
{#snippet blocksView(blocks: Block[], settled: boolean, writing: boolean, last = false)}
  {#each blocks as block, index (index)}
    {#if block.kind === "text"}
      <Markdown source={block.text} fresh={writing} {files} onfile={canOpen && conversation ? openNamed : undefined} shown={!canOpen && conversation && !machine ? (path) => shownUrl(conversation, path) : undefined} cites={webSources(blocks)} oncite={onsource ? (page, sentence) => onsource(webRef(page, sentence)) : undefined} onbeside={onbeside ? (language, text) => { const found = kindOfCode(language, text); onbeside(found.kind, found.language, text); } : undefined} />
    {:else if block.kind === "thinking"}
      <details class="aside unfold">
        <summary>{t("chat.thinking")}</summary>
        <div class="body"><p class="text muted">{block.text}</p></div>
      </details>
    {:else if oncreation && madeBy(block)}
      <CreationCard made={madeBy(block)!} open={creation === madeBy(block)!.id} onopen={oncreation} />
    {:else if block.kind === "tool"}
      <details class="aside unfold tool" class:done={block.result !== null}>
        <summary title={block.name}>{#if block.result !== null}<ToolCheck draw={writing} /><span class="visually-hidden">{t("chat.tool_done") + " · "}</span>{:else if writing}<span class="working" aria-hidden="true"></span>{/if}<span class="name">{toolLabel(block.name)}{#if toolAbout(block.arguments)}<span class="muted about">{" · " + toolAbout(block.arguments)}</span>{/if}{#if block.result === null}<span class="muted">{" · " + t("chat.tool_running")}</span>{/if}</span></summary>
        <div class="body">
          {#if askedForm(block.name, block.arguments)}
            {@const form = askedForm(block.name, block.arguments)!}
            {#if form.title}<p class="label">{form.title}</p>{/if}
            {#if form.intro}<p class="text">{form.intro}</p>{/if}
            <ol class="asked">
              {#each form.questions as question, at (at)}<li><span>{question.text}</span>{#if question.options.length}<small>{question.options.join(" · ")}</small>{/if}</li>{/each}
            </ol>
          {:else if argumentLines(block.arguments).length}
            <dl class="given">
              {#each argumentLines(block.arguments) as line, at (at)}
                <div class:long={line.long}>{#if line.name}<dt>{line.name}</dt>{/if}<dd>{#if line.long}<Code text={line.value} language={line.language} />{:else}{line.value}{/if}</dd></div>
              {/each}
            </dl>
          {/if}
          {#if block.result !== null && !askedForm(block.name, block.arguments)}
            <p class="label">{t("chat.tool_result")}</p>
            <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
            <pre tabindex="0">{block.result}</pre>
          {/if}
        </div>
      </details>
      {@render chips(toolChips(blocks, index))}
      {#if block.result !== null && suggestionOf(block.name, block.arguments)}<ConnectorSuggestion suggestion={suggestionOf(block.name, block.arguments)!} />{/if}
      {#if conversation}<Produced produced={block.produced} {conversation} {machine} {canOpen} canDelete={canDelete && settled} ondeleted={onproduced} {onask} />{/if}
    {:else if block.kind === "notice"}
      <p class="notice">{typeset(block.text)}</p>
      {#if block.advice}<Offers offers={block.advice} onapply={last ? onoffer : undefined} />{/if}
    {:else if block.kind === "dry_run"}
      <details class="aside" open>
        <summary>{t("chat.dry_run", block.title)}</summary>
        {#if block.detail}<p class="text">{block.detail}</p>{/if}
        <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
        {#if block.diff}<pre tabindex="0"><Diff text={block.diff} /></pre>{/if}
      </details>
    {:else if block.kind === "error" && block.engine}
      <EngineFailureCard message={block.message} failure={block.engine} onretry={last ? onregenerate : undefined} />
      {#if block.advice}<Offers offers={block.advice} onapply={last ? onoffer : undefined} />{/if}
    {:else if block.kind === "error" && !block.refused}
      <!-- a request the gate held back (`refused`) is not a failure: its card asks by the field once the turn is over -->
      <div class="error" role={settled ? undefined : "alert"}>
        <p>{typeset(block.message)}</p>
        {#if last && onregenerate && index === blocks.length - 1}<p><button type="button" class="button quiet retry" onclick={onregenerate}>{t("failure.retry")}</button></p>{/if}
      </div>
      {#if block.advice}<Offers offers={block.advice} onapply={last ? onoffer : undefined} />{/if}
    {/if}
  {/each}
{/snippet}

<ol class="thread" tabindex="-1" bind:this={list}>
  {#if first > 0}
    <li class="older" use:ahead={first}><button type="button" class="quiet-action" onclick={(event) => void drawOlder(event.currentTarget.closest(".scroll"))}>{t("thread.older", first)}</button></li>
  {/if}
  {#each items.slice(first) as item, offset (first + offset)}
    {@const index = first + offset}
    {#if item.role === "user"}
      <li class="mine">
        {#if onedit}
          <button type="button" class="edit" onclick={() => onedit(item)}><Icon name="pencil" size={16} /><span class="visually-hidden">{t("chat.edit")}</span></button>
        {/if}
        <div class="user">
          <h2 class="visually-hidden">{t("chat.you")}</h2>
          {@render sentView(item)}
          <p class="text">{item.text}</p>
          <p class="meta">
            {#if item.at}<time datetime={item.at}>{when(item.at)}</time>{/if}
            {#if onpin}<button type="button" class="quiet-action pin" aria-pressed={!!item.pinned} onclick={() => onpin(item.index, !item.pinned)}>{item.pinned ? t("thread.unpin") : t("thread.pin")}</button>{:else if item.pinned}<span>{t("thread.pinned")}</span>{/if}
            {#if item.versions && item.versions.count > 1}
              {@const { at, count } = item.versions}
              <span class="versions" role="group" aria-label={t("thread.versions")}>
                <button type="button" class="turn-to back" disabled={!onversion || at === 0} onclick={() => onversion?.(item.index, at - 1)}><Icon name="right" size={16} /><span class="visually-hidden">{t("thread.version_before")}</span></button>
                <span title={t("thread.versions_help")}>{at + 1} / {count}<span class="visually-hidden">{" " + t("thread.versions_help")}</span></span>
                <button type="button" class="turn-to" disabled={!onversion || at === count - 1} onclick={() => onversion?.(item.index, at + 1)}><Icon name="right" size={16} /><span class="visually-hidden">{t("thread.version_after")}</span></button>
              </span>
            {/if}
            {#if onrewind && !pending && !live}<button type="button" class="quiet-action rewind" title={t("rewind.help")} onclick={() => onrewind(item.index)}>{t("rewind.here")}</button>{/if}
          </p>
        </div>
      </li>
    {:else}
      <li class="assistant">
        <h2 class="who"><img src="/logo.svg" alt="" width="22" height="22" />{t("chat.assistant")}</h2>
        {#if correcting && correcting.index === item.written}
          {@render blocksView(aboveCorrection(item.blocks), !live, false)}
          <form class="correct" onsubmit={keepCorrection}>
            <label for="correct-answer">{t("thread.correct_label")}</label>
            <textarea id="correct-answer" rows="6" maxlength="200000" bind:value={correcting.text} onkeydown={(event) => event.key === "Escape" && correcting.text === correcting.before && delete corrections[conversation]}></textarea>
            <div class="answer-actions"><button type="submit" class="button primary" disabled={saving || !oncorrect || !correcting.text.trim()}>{t("thread.correct_keep")}</button><button type="button" class="button" onclick={() => delete corrections[conversation]}>{t("chat.cancel")}</button></div>
          </form>
        {:else}
          {@render blocksView(item.blocks, !live, false, index === items.length - 1 && !pending && !live)}
        {/if}
        {@render chips(sourcesOfAnswer(item.blocks))}
        {#if onsource}<WebSources blocks={item.blocks} asked={() => saidBefore(index)} onopen={(page) => onsource(webRef(page))} />{/if}
        {#if item.sent}{@render went(item.sent)}{/if}
        {#if answerText(item.blocks) && !(correcting && correcting.index === item.written)}
          <div class="answer-actions">
            {#if oncontinue && item.unfinished && index === lastAnswer && index === items.length - 1 && !pending && !live}<button type="button" class="quiet-action go-on" title={t("thread.continue_help")} onclick={oncontinue}><Icon name="play" size={16} />{t("thread.continue")}</button>{/if}
            <button type="button" class="quiet-action copy" onclick={() => copy(item.blocks, index)}>{copied === index ? t("chat.copied") : t("chat.copy")}</button>
            <ReadAloud id={`${machine}/${conversation}/${index}`} text={answerText(item.blocks)} />
            {#if onbeside && answerText(item.blocks).length > LONG}<button type="button" class="quiet-action open-beside" onclick={() => onbeside("document", "", answerText(item.blocks))}>{t("creation.open_beside")}</button>{/if}
            {#if onregenerate && index === lastAnswer && !pending && !live}<button type="button" class="quiet-action regenerate" onclick={onregenerate}>{t("chat.regenerate")}</button>{/if}
            {#if redo.length && index === lastAnswer && !pending && !live}<Menu lines={redo} label={t("online.redo_label")} triggerClass="quiet-action redo">{#snippet trigger()}<Icon name="cloud" size={16} />{t("online.redo")}{/snippet}</Menu>{/if}
            {#if redoFrom && index !== lastAnswer && !pending && !live}
              {@const lines = redoFrom(forkPoint(items, index) ?? -1)}
              {#if lines.length}<Menu {lines} label={t("online.redo_label")} triggerClass="quiet-action redo">{#snippet trigger()}<Icon name="cloud" size={16} />{t("online.redo")}{/snippet}</Menu>{/if}
            {/if}
            {#if othersOf(item, index).length}<Menu lines={othersOf(item, index)} label={t("thread.others")} title={t("thread.others")} triggerClass="quiet-action others">{#snippet trigger()}<Icon name="more" size={16} />{/snippet}</Menu>{/if}
            {#if verifying && index === lastAnswer}<span class="when" role="status">{t("thread.verifying")}</span>{/if}
            {#if item.edited}<span class="when">{t("thread.corrected")}</span>{/if}
            {#if item.at}<time class="when" datetime={item.at}>{when(item.at)}</time>{/if}
          </div>
        {/if}
        {#if advice && onadvice && index === lastAnswer && !pending && !live}<OnlineAdvice {advice} {onadvice} {onprepare} />{/if}
      </li>
    {/if}
  {/each}
  {#if pending}
    <li class="mine enter">
      <div class="user">
        <h2 class="visually-hidden">{t("chat.you")}</h2>
        {@render sentView(pending)}
        <p class="text">{pending.text}</p>
      </div>
    </li>
  {/if}
  {#if live}
    <li class="assistant enter">
      <h2 class="who"><LutinFace mood={answerMood(true, live.blocks.length === 0, modelLoaded) === "sleep" ? "sleep" : "thinking"} size={22} />{t("chat.assistant")}</h2>
      {@render blocksView(live.blocks, false, !live.done)}
      {@render chips(sourcesOfAnswer(live.blocks))}
      {#if live.sent}{@render went(live.sent)}{/if}
      {#if live.tasks.length}
        <div class="tasks">
          <p class="label">{t("chat.tasks")}</p>
          <ul>
            {#each live.tasks as task, index (index)}
              <li class={task.state}>
                {task.text}
                <span class="muted">{" · " + t(task.state === "done" ? "chat.task_done" : task.state === "in_progress" ? "chat.task_in_progress" : "chat.task_todo")}</span>
              </li>
            {/each}
          </ul>
        </div>
      {/if}
      <p class="status" aria-live="polite">{#if !live.done}<span class="dots" aria-hidden="true"><i></i><i></i><i></i></span>{#if !live.status && !live.blocks.length && waiting}<span>{t(waiting.key, waiting.name || t("chat.untitled"))}{#if waiting.more}{" "}{t("chat.waits.more", waiting.more)}{/if} <a href={waiting.href}>{t(waiting.link)}</a></span>{:else}{live.status || t("chat.working")}{/if}{/if}</p>
    </li>
  {/if}
</ol>
{#if notOpened}<p class="not-opened" role="alert">{notOpened}</p>{/if}

<style>
  /* A file that could not be opened: said where one is looking, above the message box, then gone. */
  .not-opened {
    position: sticky;
    bottom: var(--space-3);
    z-index: 2;
    align-self: center;
    max-width: 40rem;
    margin: 0 auto;
    padding: var(--space-2) var(--space-4);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
    background: var(--color-surface);
    box-shadow: var(--shadow-2, none);
  }

  .versions {
    display: inline-flex;
    align-items: center;
    font-variant-numeric: tabular-nums;
  }

  .turn-to {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 2rem;
    height: 2rem;
    border: 0;
    border-radius: var(--radius-pill);
    background: transparent;
    color: inherit;
    cursor: pointer;
  }

  .turn-to:hover:not(:disabled) {
    background: var(--color-surface);
    color: var(--color-text);
  }

  .turn-to:disabled {
    opacity: 0.35;
    cursor: default;
  }

  .turn-to.back :global(svg) {
    transform: scaleX(-1);
  }

  .quiet-action.go-on {
    display: inline-flex;
    align-items: center;
    gap: var(--space-1);
  }

  .thread :global(.quiet-action.go-on) {
    border-color: var(--color-accent);
    color: var(--color-accent-text);
    font-weight: var(--weight-strong);
  }

  .correct {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
  }

  .correct label {
    font-size: var(--text-sm);
    font-weight: var(--weight-strong);
  }

  .correct textarea {
    width: 100%;
    max-height: 60vh;
    padding: var(--space-3);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-md);
    background: var(--color-bg);
    color: var(--color-text);
    font: inherit;
    line-height: 1.5;
    field-sizing: content;
    resize: vertical;
  }

  .went {
    display: inline-flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-1) var(--space-2);
    align-self: flex-start;
    margin: 0;
    padding: var(--space-1) var(--space-3);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-pill);
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .error p {
    margin: 0;
  }

  .thread:focus {
    outline: none;
  }

  .thread {
    display: flex;
    flex-direction: column;
    gap: var(--space-5);
    width: 100%;
    max-width: var(--chat-width);
    margin: 0 auto;
    padding: var(--space-4);
    list-style: none;
  }

  .thread > li {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    min-width: 0;
  }

  .older {
    text-align: center;
  }

  .thread > li.mine {
    flex-direction: row;
    align-items: center;
    justify-content: flex-end;
    gap: var(--space-1);
  }

  .edit {
    display: inline-flex;
    flex: none;
    align-items: center;
    justify-content: center;
    width: var(--target);
    height: var(--target);
    border: 0;
    border-radius: var(--radius-pill);
    background: transparent;
    color: var(--color-text-muted);
    cursor: pointer;
  }

  .edit:hover {
    background: var(--color-surface-raised);
    color: var(--color-text);
  }

  /* With a mouse, the button shows when the message is pointed at or reached with the keyboard; on a touch screen it is always there. */
  @media (hover: hover) {
    .edit {
      opacity: 0;
    }

    .mine:hover .edit,
    .edit:focus-visible {
      opacity: 1;
    }
  }

  .user {
    min-width: 0;
    max-width: 85%;
    padding: var(--space-3) var(--space-4);
    border-radius: var(--radius-lg) var(--radius-lg) var(--radius-sm) var(--radius-lg);
    background: var(--color-accent-soft);
  }

  .who {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    font-size: var(--text-sm);
    font-weight: 650;
  }

  .sent {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
    margin-bottom: var(--space-2);
  }

  .sent img {
    max-width: 100%;
    max-height: 14rem;
    border-radius: var(--radius-md);
    object-fit: contain;
  }

  .files {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    margin: 0 0 var(--space-2);
    padding: 0;
    list-style: none;
    font-size: var(--text-sm);
  }

  .files a {
    color: var(--color-accent-text);
    overflow-wrap: anywhere;
  }

  .files li {
    display: flex;
    align-items: center;
    gap: var(--space-2);
  }

  .text {
    white-space: pre-wrap;
    overflow-wrap: anywhere;
  }

  .muted {
    color: var(--color-text-muted);
  }

  .label {
    margin-top: var(--space-2);
    font-size: var(--text-xs);
    font-weight: 600;
    color: var(--color-text-muted);
  }

  .aside {
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
    background: var(--color-surface);
    font-size: var(--text-sm);
  }

  .aside summary {
    cursor: pointer;
    font-weight: 600;
  }

  .aside summary .about {
    font-weight: 400;
    overflow-wrap: anywhere;
  }

  /* What arrives while the person watches: the message sent and the answer rise a little and appear (styles/tokens.css, « Motion »);
     a conversation that opens shows its messages at once. */
  .enter {
    animation: rise var(--motion-slow) var(--ease-spring) both;
  }

  @keyframes rise {
    from {
      opacity: 0;
      transform: translateY(var(--motion-rise));
    }
  }

  /* A reasoning or a tool unfolds: its content comes down a little and appears. Closing is immediate. */
  .unfold[open] > .body {
    animation: unfold var(--motion-base) var(--ease-standard);
  }

  @keyframes unfold {
    from {
      opacity: 0;
      transform: translateY(calc(-1 * var(--motion-rise)));
    }
  }

  .tool summary :global(.check) {
    margin-right: var(--space-1);
  }

  /* A tool at work: one dot at the beat of work, only while the answer is being written. */
  .working {
    display: inline-block;
    width: 8px;
    height: 8px;
    margin: 0 var(--space-2) 0 var(--space-1);
    border-radius: var(--radius-pill);
    background: var(--color-accent);
    vertical-align: 1px;
    animation: breathe var(--motion-working) ease-in-out infinite;
  }

  pre {
    max-height: 20rem;
    margin: var(--space-1) 0 0;
    padding: var(--space-2) var(--space-3);
    position: relative; /* the positioned texts inside (hidden for the eyes) scroll with it, never lengthen an outer area */
    overflow: auto;
    border-radius: var(--radius-sm);
    background: var(--color-code-bg);
    white-space: pre-wrap;
    overflow-wrap: anywhere;
  }

  .given {
    display: grid;
    gap: var(--space-1);
    margin: 0;
    font-size: var(--text-sm);
  }

  .given div {
    display: flex;
    gap: var(--space-2);
    min-width: 0;
  }

  .given div.long {
    flex-direction: column;
    gap: 0;
  }

  .given dt {
    flex: none;
    color: var(--color-text-muted);
  }

  .given dd {
    min-width: 0;
    margin: 0;
    overflow-wrap: anywhere;
  }

  .asked {
    display: grid;
    gap: var(--space-2);
    margin: 0;
    padding-inline-start: 1.4em;
  }

  .asked small {
    display: block;
    color: var(--color-text-muted);
  }

  .notice {
    padding: var(--space-2) var(--space-3);
    border-radius: var(--radius-md);
    background: var(--color-warning-soft);
    font-size: var(--text-sm);
  }

  .error {
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-danger);
    border-radius: var(--radius-md);
    background: var(--color-danger-soft);
  }

  .tasks ul {
    margin: var(--space-1) 0 0;
    padding-left: var(--space-5);
    font-size: var(--text-sm);
  }

  .tasks li.done {
    color: var(--color-text-muted);
    text-decoration: line-through;
  }

  .status {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    min-height: 1.5em;
    font-size: var(--text-sm);
    color: var(--color-text-muted);
  }

  /* Three dots that breathe while Lutin works; still when animations are reduced or off (styles/base.css). */
  .dots {
    display: inline-flex;
    gap: 4px;
  }

  .dots i {
    width: 6px;
    height: 6px;
    border-radius: var(--radius-pill);
    background: var(--color-accent);
    animation: breathe var(--motion-working) ease-in-out infinite;
  }

  .dots i:nth-child(2) {
    animation-delay: var(--motion-stagger);
  }

  .dots i:nth-child(3) {
    animation-delay: calc(2 * var(--motion-stagger));
  }

  @keyframes breathe {
    0%,
    80%,
    100% {
      opacity: 0.25;
      transform: scale(0.8);
    }

    40% {
      opacity: 1;
      transform: scale(1);
    }
  }

  .answer-actions {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: calc(var(--target) - 2rem) var(--space-2); /* two rows of 2rem: the areas touched, 44 px high, do not overlap */
    margin-top: var(--space-1);
  }

  .thread :global(.quiet-action) {
    min-height: 2rem;
    padding: 0 var(--space-2);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-pill);
    background: none;
    color: var(--color-text-muted);
    font: inherit;
    font-size: var(--text-xs);
    cursor: pointer;
    white-space: nowrap; /* a row that is too short wraps between two actions, not inside one */
  }

  .thread :global(.quiet-action:hover) {
    color: var(--color-text);
  }

  .meta {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: flex-end;
    gap: var(--space-2);
    margin: var(--space-1) 0 0;
    color: var(--color-text-muted);
    font-size: var(--text-xs);
  }

  .when {
    align-self: center;
    color: var(--color-text-muted);
    font-size: var(--text-xs);
  }

  .thread :global(.redo) {
    display: inline-flex;
    align-items: center;
    gap: var(--space-1);
  }
</style>
