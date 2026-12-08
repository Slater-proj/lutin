<script lang="ts">
  // The field and its button (send, or stop while an answer is written), the files attached, and under it the room taken in the context.
  import AttachmentBar from "./AttachmentBar.svelte";
  import Icon from "./Icon.svelte";
  import { uploading, type Attachment } from "../lib/attachments";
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
  } = $props();
</script>

<form class="composer" {onsubmit} ondragover={(event) => event.preventDefault()} {ondrop}>
  <AttachmentBar {attachments} {onadd} {onremove} disabled={busy} machine={where} />
  <label class="visually-hidden" for="message">{t("chat.message")}</label>
  <textarea id="message" rows="1" placeholder={t("chat.placeholder")} aria-describedby="keys" bind:value={draft} bind:this={box} {onkeydown} {onpaste}></textarea>
  {#if busy}
    <button type="button" class="round stop" onclick={onstop}><Icon name="stop" /><span class="visually-hidden">{t("chat.stop")}</span></button>
  {:else}
    <button type="submit" class="round send" disabled={!draft.trim() || uploading(attachments)}><Icon name="send" /><span class="visually-hidden">{t("chat.send")}</span></button>
  {/if}
</form>
<!-- As LM Studio does: the room taken in the context and the speed stay under the field once the answer is written (those of the last answer of this
     conversation), not only while it is written. The keys are said while nothing is known yet. -->
<p class="meter" id="keys">
  {#if meterContext}
    {#if meterContext.total > 0}<progress class="context-gauge" max={meterContext.total} value={Math.min(meterContext.used, meterContext.total)} aria-hidden="true"></progress>{/if}
    {t("chat.tokens", meterContext.used, meterContext.total)}{meterContext.total > 0 ? " (" + Math.round((100 * meterContext.used) / meterContext.total) + " %)" : ""}{meterSpeed
      ? " · " + t("chat.speed", meterSpeed)
      : ""}{meterCached ? " · " + t("chat.cached", meterCached) : ""}
  {:else if meterSpeed}{t("chat.speed", meterSpeed)}{:else}{t("chat.keys")}{/if}
</p>

<style>
  /* The field and its button are one rounded box; the box shows the focus of the field. */
  .composer {
    display: flex;
    flex-wrap: wrap;
    align-items: flex-end;
    gap: var(--space-2);
    padding: var(--space-2);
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

  textarea {
    flex: 1;
    min-width: 8rem;
    min-height: var(--target);
    max-height: 12rem;
    padding: 0.6rem 0;
    border: 0;
    outline: none;
    background: transparent;
    resize: none;
    field-sizing: content;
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
</style>
