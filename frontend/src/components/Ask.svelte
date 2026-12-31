<script lang="ts">
  // One question before something is done, or one text to write: a dialog (bits-ui, ADR 0058: the focus stays inside, Escape cancels, the focus goes back).
  import { AlertDialog } from "bits-ui";
  import type { Snippet } from "svelte";
  import { t } from "../lib/messages";

  let { title, text = "", field = "", value = "", long = false, ok, danger = false, problem = "", busy = false, onok, oncancel, children }: {
    title: string;
    text?: string;
    /** The name of the field; none: the dialog only asks for a yes. */
    field?: string;
    value?: string;
    /** The field takes several lines. */
    long?: boolean;
    ok: string;
    danger?: boolean;
    /** Why the last try was refused: the dialog stays, with what was typed. */
    problem?: string;
    busy?: boolean;
    onok: (value: string) => void;
    oncancel: () => void;
    /** What the question is about, under its text. */
    children?: Snippet;
  } = $props();

  // svelte-ignore state_referenced_locally (the text to start from: what is typed is the person's)
  let typed = $state(value);
  const ready = $derived(!busy && (!field || typed.trim() !== ""));

  function submit(event: SubmitEvent): void {
    event.preventDefault();
    if (ready) onok(typed.trim());
  }
</script>

<AlertDialog.Root open onOpenChange={(open) => { if (!open) oncancel(); }}>
  <AlertDialog.Portal>
    <AlertDialog.Overlay class="ask-veil" />
    <AlertDialog.Content class="ask" onOpenAutoFocus={(event) => { event.preventDefault(); document.querySelector<HTMLElement>(".ask [data-first]")?.focus(); }}>
      <form onsubmit={submit}>
        <AlertDialog.Title class="ask-title">{title}</AlertDialog.Title>
        <AlertDialog.Description class="ask-text">{text}</AlertDialog.Description>
        {#if field}
          <label class="ask-field">{field}
            {#if long}<textarea data-first rows="5" bind:value={typed}></textarea>{:else}<input data-first type="text" autocomplete="off" bind:value={typed} />{/if}
          </label>
        {/if}
        {@render children?.()}
        {#if problem}<p class="ask-problem" role="alert">{problem}</p>{/if}
        <div class="ask-actions">
          <button type="button" class="button" data-first={field ? undefined : true} onclick={oncancel}>{t("chat.cancel")}</button>
          <button type="submit" class={"button " + (danger ? "danger" : "primary")} disabled={!ready}>{ok}</button>
        </div>
      </form>
    </AlertDialog.Content>
  </AlertDialog.Portal>
</AlertDialog.Root>

<style>
  /* Drawn at the end of the page (a portal): the rules cannot be scoped to this component. */
  :global(.ask-veil) {
    position: fixed;
    inset: 0;
    z-index: 40;
    background: var(--color-scrim);
  }

  :global(.ask) {
    position: fixed;
    top: 14vh;
    left: 50%;
    z-index: 41;
    width: min(32rem, calc(100% - 2 * var(--space-4)));
    max-height: 76vh;
    padding: var(--space-5);
    overflow: auto;
    transform: translateX(-50%);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
    box-shadow: var(--shadow-3);
    outline: none;
  }

  :global(.ask form) {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
  }

  :global(.ask-title) {
    margin: 0;
    font-size: var(--text-lg);
    font-weight: var(--weight-strong);
    line-height: var(--line-tight);
  }

  :global(.ask-text) {
    margin: 0;
    color: var(--color-text-muted);
  }

  :global(.ask-text:empty) {
    display: none;
  }

  .ask-field {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    font-weight: var(--weight-strong);
  }

  .ask-field textarea,
  .ask-field input {
    width: 100%;
    font-weight: var(--weight-normal);
    resize: vertical;
  }

  .ask-problem {
    margin: 0;
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-danger);
    border-radius: var(--radius-md);
    background: var(--color-danger-soft);
  }

  .ask-actions {
    display: flex;
    flex-wrap: wrap;
    justify-content: flex-end;
    gap: var(--space-2);
  }
</style>
