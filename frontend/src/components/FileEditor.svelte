<script lang="ts">
  // A text file of a project, changed in the page: read when it opens, written with « Save » (Ctrl+S), never over what someone else wrote meanwhile.
  import { Dialog } from "bits-ui";
  import { onMount } from "svelte";
  import { api, ApiError } from "../lib/api";
  import { textPath } from "../lib/folder_files";
  import { holdsUnsaved } from "../lib/stale_page.svelte";
  import { t } from "../lib/messages";
  import { explainError } from "../lib/session_rights";
  import Ask from "./Ask.svelte";
  import Icon from "./Icon.svelte";

  let { project, path, onclose, onsaved }: { project: string; path: string; onclose: () => void; onsaved: () => void } = $props();

  type Read = { path: string; text: string; stamp: string };
  let read = $state<Read | null>(null);
  let text = $state("");
  let busy = $state(false);
  let problem = $state("");
  let notice = $state("");
  let outdated = $state(false); // written elsewhere since it was read
  let leaving = $state(false);
  const plain = (value: string): string => value.replace(/\r\n/g, "\n"); // what a field holds
  const changed = $derived(read !== null && text !== plain(read.text));

  async function load(): Promise<void> {
    problem = "";
    outdated = false;
    try {
      read = await api<Read>("GET", textPath(project, path));
      text = plain(read.text);
    } catch (cause) {
      problem = explainError(cause);
    }
  }

  async function save(): Promise<void> {
    if (!read || !changed || busy) return;
    busy = true;
    problem = "";
    notice = "";
    const sent = text;
    try {
      read = await api<Read>("PUT", textPath(project), { path, text: sent, stamp: read.stamp });
      notice = t("files.saved");
      onsaved();
    } catch (cause) {
      outdated = cause instanceof ApiError && cause.code === "changed";
      problem = explainError(cause);
    }
    busy = false;
  }

  function leave(): void {
    if (changed) leaving = true;
    else onclose();
  }

  function onkeydown(event: KeyboardEvent): void {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
      event.preventDefault();
      void save();
    }
  }

  onMount(() => {
    void load();
    return holdsUnsaved(() => changed);
  });
</script>

<Dialog.Root open onOpenChange={(open) => { if (!open) leave(); }}>
  <Dialog.Portal>
    <Dialog.Overlay class="ask-veil" />
    <Dialog.Content class="file-editor" {onkeydown} interactOutsideBehavior="ignore" onEscapeKeydown={(event) => { event.preventDefault(); leave(); }}>
      <header>
        <Dialog.Title class="file-editor-title">{path.split("/").at(-1)}</Dialog.Title>
        <button type="button" class="button quiet" onclick={leave}><Icon name="close" size={16} />{t("files.close")}</button>
      </header>
      <Dialog.Description class="file-editor-where">{path}</Dialog.Description>
      {#if read}
        <textarea aria-label={t("files.content", path)} bind:value={text} oninput={() => (notice = "")} spellcheck="false" readonly={busy}></textarea>
      {:else if !problem}<p role="status">{t("projects.reading")}</p>{/if}
      {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
      <footer>
        <span class="said" role="status">{notice || (changed ? t("files.unsaved") : "")}</span>
        {#if outdated}<button type="button" class="button quiet" onclick={() => void load()}>{t("files.read_again")}</button>{/if}
        <button type="button" class="button primary" disabled={!changed || busy} onclick={() => void save()}>{t("files.save")}</button>
      </footer>
    </Dialog.Content>
  </Dialog.Portal>
</Dialog.Root>

{#if leaving}<Ask title={t("files.leave_title")} text={t("files.leave_text")} ok={t("files.leave_yes")} danger onok={onclose} oncancel={() => (leaving = false)} />{/if}

<style>
  /* Drawn at the end of the page (a portal): the rules cannot be scoped to this component. */
  :global(.file-editor) {
    position: fixed;
    inset: 50% auto auto 50%;
    z-index: 41;
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    width: min(72rem, 94vw);
    height: min(56rem, 90dvh);
    padding: var(--space-4);
    transform: translate(-50%, -50%);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
    box-shadow: var(--shadow-3);
  }

  :global(.file-editor-title) {
    flex: 1;
    min-width: 0;
    margin: 0;
    overflow: hidden;
    font-size: var(--text-lg);
    font-weight: var(--weight-strong);
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  :global(.file-editor-where) {
    color: var(--color-text-muted);
    font-family: var(--font-mono);
    font-size: var(--text-xs);
    overflow-wrap: anywhere;
  }

  header,
  footer {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
  }

  header .button {
    display: inline-flex;
    align-items: center;
    gap: var(--space-1);
  }

  .said {
    flex: 1;
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  textarea {
    flex: 1;
    width: 100%;
    min-height: 0;
    padding: var(--space-3);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-md);
    background: var(--color-code-bg);
    color: var(--color-text);
    font-family: var(--font-mono);
    font-size: var(--text-sm);
    line-height: 1.5;
    resize: none;
    tab-size: 4;
  }

  p {
    margin: 0;
  }

  .problem {
    color: var(--color-danger);
  }

  @media (max-width: 600px) {
    :global(.file-editor) {
      inset: 0;
      width: 100%;
      height: 100dvh;
      transform: none;
      border: 0;
      border-radius: 0;
    }
  }
</style>
