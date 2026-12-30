<script lang="ts">
  // One box: the files attached, the field, then one row (attach, commands, how this conversation answers, what it may do, the model, send or stop), and
  // under it the room taken in the context.
  import type { Snippet } from "svelte";
  import AttachmentBar from "./AttachmentBar.svelte";
  import AttachmentList from "./AttachmentList.svelte";
  import DictateButton from "./DictateButton.svelte";
  import DictationStrip from "./DictationStrip.svelte";
  import Icon from "./Icon.svelte";
  import { onDestroy, tick, untrack } from "svelte";
  import { uploading, type Attachment } from "../lib/attachments";
  import { createDictation, inserted } from "../lib/dictation.svelte";
  import { t } from "../lib/messages";

  let {
    attachments,
    busy,
    where,
    draft = $bindable(),
    box = $bindable(),
    meterContext,
    meterSpeed,
    meterCached = null,
    onsubmit,
    ondrop,
    onkeydown,
    onpaste,
    onadd,
    onremove,
    onstop,
    oncommands,
    option = "",
    answering = "",
    conversation = "",
    controls,
  }: {
    attachments: Attachment[];
    busy: boolean;
    where: string; // the machine that holds the conversation: "" for this one
    draft: string;
    box: HTMLTextAreaElement | null;
    meterContext: { used: number; total: number } | null;
    meterSpeed: number | null;
    meterCached?: number | null;
    onsubmit: (event: SubmitEvent) => void;
    ondrop: (event: DragEvent) => void;
    onkeydown: (event: KeyboardEvent) => void;
    onpaste: (event: ClipboardEvent) => void;
    onadd: (files: File[]) => Promise<void>;
    onremove: (key: string) => void;
    onstop: () => Promise<void>;
    oncommands: () => void; // shows the list of the « / » commands
    option?: string; // the marked line of that list, while it is open: the field keeps the focus
    answering?: string; // who will answer, for what is dictated (lib/sound_files.ts)
    conversation?: string; // what is dictated for one does not go in another
    /** What is chosen for this conversation: its mode, its tools, its model. */
    controls?: Snippet;
  } = $props();

  // What is said goes where the cursor is, and the person goes on from there: nothing is sent by itself.
  const dictation = createDictation({
    answering: () => answering,
    oninsert: (said) => {
      const end = draft.length;
      const put = inserted(draft, box?.selectionStart ?? end, box?.selectionEnd ?? end, said);
      draft = put.text;
      void tick().then(() => {
        box?.focus();
        box?.setSelectionRange(put.caret, put.caret);
      });
    },
  });
  let shown = untrack(() => conversation);
  $effect(() => {
    if (conversation !== shown) dictation.cancel();
    shown = conversation;
  });
  onDestroy(() => dictation.cancel());
</script>

<form class="composer" {onsubmit} ondragover={(event) => event.preventDefault()} {ondrop}>
  <AttachmentList {attachments} {onremove} machine={where} />
  <DictationStrip {dictation} />
  <label class="visually-hidden" for="message">{t("chat.message")}</label>
  <div class="field">
    <textarea id="message" rows="1" placeholder={t("chat.placeholder")} aria-describedby="keys" aria-autocomplete={option ? "list" : undefined} aria-controls={option ? "slash-list" : undefined} aria-activedescendant={option || undefined} bind:value={draft} bind:this={box} {onkeydown} {onpaste}></textarea>
    <DictateButton {dictation} />
  </div>
  <div class="row">
    <AttachmentBar {onadd} disabled={busy} />
    <button type="button" class="round commands" title={t("slash.open")} onclick={oncommands}><Icon name="slash" /><span class="visually-hidden">{t("slash.open")}</span></button>
    {@render controls?.()}
    {#if busy}
      <button type="button" class="round stop" onclick={onstop}><Icon name="stop" /><span class="visually-hidden">{t("chat.stop")}</span></button>
    {:else}
      <button type="submit" class="round send" disabled={!draft.trim() || uploading(attachments)}><Icon name="send" /><span class="visually-hidden">{t("chat.send")}</span></button>
    {/if}
  </div>
</form>
<!-- As LM Studio does: the room taken in the context and the speed stay under the field once the answer is written (those of the last answer of this
     conversation), not only while it is written. The keys are said while nothing is known yet. -->
<p class="meter" id="keys" title={meterContext ? t("chat.filled_help", t("chat.tokens", meterContext.used, meterContext.total)) + (meterCached ? " · " + t("chat.cached", meterCached) : "") : undefined}>
  {#if meterContext}
    {#if meterContext.total > 0}<progress class="context-gauge" max={meterContext.total} value={Math.min(meterContext.used, meterContext.total)} aria-hidden="true"></progress>{/if}
    {meterContext.total > 0 ? t("chat.filled", Math.round((100 * meterContext.used) / meterContext.total)) : t("chat.tokens", meterContext.used, meterContext.total)}{meterSpeed ? " · " + t("chat.speed", meterSpeed) : ""}
  {:else if meterSpeed}{t("chat.speed", meterSpeed)}{:else}<span class="keys">{t("chat.keys")}</span>{/if}
</p>

<style>
  /* a phone has no Shift key */
  @media (hover: none) and (pointer: coarse) {
    .keys {
      display: none;
    }
  }

  /* The field and its button are one rounded box; the box shows the focus of the field. */
  .composer {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    padding: var(--space-2);
    container-type: inline-size;
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-xl);
    background: var(--color-surface);
    box-shadow: var(--shadow-raised);
  }

  .composer:focus-within {
    border-color: var(--color-accent);
    box-shadow:
      0 0 0 3px color-mix(in srgb, var(--color-accent) 35%, transparent),
      var(--shadow-raised);
  }

  /* The microphone is at the end of the field, on its last line. */
  .field {
    display: flex;
    align-items: flex-end;
  }

  textarea {
    flex: 1;
    min-width: 0;
    min-height: var(--target);
    max-height: 12rem;
    padding: 0.6rem var(--space-2);
    border: 0;
    outline: none;
    background: transparent;
    resize: none;
    field-sizing: content;
  }

  .row {
    display: flex;
    align-items: center;
    gap: var(--space-1);
  }

  .commands {
    background: transparent;
    color: var(--color-text-muted);
  }

  .commands:hover {
    background: var(--color-surface-raised);
    color: var(--color-text);
  }

  /* The model takes what is left, at the end of the row, next to « send »; its name is cut rather than pushed out. */
  .row > :global(.pick-model) {
    flex: 0 100000 auto; /* down to its smallest before the mode gives a pixel: one pixel less is already « Géné… » */
    min-width: var(--target);
    margin-inline-start: auto;
  }

  .row > :global(.pick-model .pick-text) {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  /* The mode and the style too, when the style has a long name: « send » never leaves the box. */
  .row > :global(.pick-mode) {
    flex: 0 1 auto;
    min-width: var(--target);
  }

  @container (min-width: 42rem) {
    .row > :global(.pick-model) {
      min-width: 8rem; /* enough of its name to know which one answers */
    }
  }

  /* Without the choices (a conversation held by another machine), « send » stays at the end. */
  .row > .round:last-child {
    margin-inline-start: var(--space-1);
  }

  .row:not(:has(:global(.pick-model))) > .round:last-child {
    margin-inline-start: auto;
  }

  @container (max-width: 38rem) {
    .row > .commands {
      display: none; /* « / » typed in the field opens the same list */
    }

    .row > :global(.pick) {
      gap: var(--space-1);
      padding: 0 var(--space-2);
    }

    .row > :global(.pick > .icon:last-child) {
      display: none; /* the arrow: on a phone the name of the model needs that room */
    }

    .row > :global(.pick-mode .pick-text),
    .row > :global(.pick-tools .pick-text) {
      position: absolute;
      width: 1px;
      height: 1px;
      overflow: hidden;
      clip-path: inset(50%);
      white-space: nowrap;
    }
  }

  /* Short of room, the arrows of the choices go first: the name of the model is worth more. */
  @container (max-width: 46rem) {
    .row > :global(.pick > .icon:last-child) {
      display: none;
    }

    /* one more button: the drawing of the mode rather than « Géné… » */
    .row:has(> :global(.other-place)) > :global(.pick-mode .pick-text) {
      position: absolute;
      width: 1px;
      height: 1px;
      overflow: hidden;
      clip-path: inset(50%);
      white-space: nowrap;
    }
  }

  /* A phone with one more button (« one message elsewhere »): who answers goes on a line of its own, its name whole, with « send ». */
  @container (max-width: 26rem) {
    .row:has(> :global(.other-place)) {
      flex-wrap: wrap;
    }

    .row:has(> :global(.other-place)) > :global(.pick-model) {
      flex: 1 1 60%;
      justify-content: flex-start;
      margin-inline-start: 0;
    }
  }

  /* The narrowest phones, or a panel pulled wide: « send » goes under the choices rather than out of the box. */
  @container (max-width: 20rem) {
    .row {
      flex-wrap: wrap;
    }
  }

  .round {
    display: inline-flex;
    flex: none;
    align-items: center;
    justify-content: center;
    width: var(--target);
    height: var(--target);
    border: 0;
    border-radius: var(--radius-pill);
    cursor: pointer;
  }

  .send {
    background: var(--color-accent);
    color: var(--color-on-accent);
  }

  .send:hover:not(:disabled) {
    background: var(--color-accent-hover);
  }

  .send:disabled {
    background: var(--color-surface-raised);
    color: var(--color-text-muted);
    cursor: not-allowed;
  }

  .stop {
    background: var(--color-danger-soft);
    color: var(--color-danger);
  }

  .meter {
    flex: none;
    min-height: 1.4em;
    font-size: var(--text-xs);
    text-align: center;
    color: var(--color-text-muted);
    font-variant-numeric: tabular-nums;
  }

  .context-gauge {
    width: 4rem;
    height: 0.35rem;
    margin-right: var(--space-2);
    vertical-align: middle;
    accent-color: var(--color-accent);
  }

  /* one line on a phone: the words say what the gauge draws */
  @media (max-width: 480px) {
    .context-gauge {
      display: none;
    }
  }
</style>
