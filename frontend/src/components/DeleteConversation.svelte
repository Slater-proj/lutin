<script lang="ts">
  // The deletion of a conversation, with what it created (GET /conversations/{id}/derived-files): the files it wrote that are still there and
  // still as it left them can be sent to the trash, one by one, none ticked by default. A file changed since, or outside the folder, is listed and
  // cannot be ticked. Nothing is deleted before the person presses the button. Ticking needs the configurator right (the server refuses it anyway).
  import { onMount } from "svelte";
  import { api } from "../lib/api";
  import { toggled, toTrash, type DerivedFile } from "../lib/derived_files";
  import { formatBytes } from "../lib/format";
  import { quoted, language, t } from "../lib/messages";
  import { giveFocusBack, keepFocusInside } from "../lib/focus_trap";
  import { loadRights, may } from "../lib/rights.svelte";

  let { entry, onconfirm, oncancel }: { entry: { id: string; title: string }; onconfirm: (trash: string[]) => void; oncancel: () => void } = $props();

  let files = $state<DerivedFile[]>([]);
  let ticked = $state<string[]>([]);
  const allowed = $derived(may());
  let cancelButton = $state<HTMLButtonElement | null>(null);
  const count = $derived(toTrash(files, ticked).length);

  onMount(() => {
    const opener = document.activeElement;
    cancelButton?.focus();
    const id = entry.id; // read now: the page may close the dialog (and drop `entry`) before the answers below arrive
    let open = true;
    void (async () => {
      await loadRights();
      const read = (await api<{ files: DerivedFile[] }>("GET", `/conversations/${encodeURIComponent(id)}/derived-files`).catch(() => ({ files: [] }))).files;
      if (open) files = read;
    })();
    return () => {
      open = false;
      giveFocusBack(opener, "#message", ".list .new");
    };
  });

  let dialog = $state<HTMLElement | null>(null);

  function onKey(event: KeyboardEvent): void {
    if (event.key === "Escape") oncancel();
    else keepFocusInside(dialog, event);
  }
</script>

<svelte:window onkeydown={onKey} />

<div class="backdrop" role="presentation" onclick={oncancel}></div>
<div class="dialog delete-conversation" bind:this={dialog} role="alertdialog" aria-modal="true" aria-labelledby="delete-title" aria-describedby="delete-text">
  <h2 id="delete-title">{t("chat.delete_title")}</h2>
  <p class="name" title={entry.title || undefined}>{quoted(entry.title || t("chat.untitled"))}</p>
  <p id="delete-text">{t("chat.delete_text")}</p>
  {#if files.length}
    <section class="derived" aria-labelledby="derived-title">
      <h3 id="derived-title">{t("chat.derived_title", files.length)}</h3>
      <p class="muted">{allowed ? t("chat.derived_hint") : t("chat.derived_needs_right")}</p>
      <ul>
        {#each files as file (file.path)}
          <li>
            {#if file.offered && allowed}
              <label class="file">
                <input type="checkbox" checked={ticked.includes(file.path)} onchange={(event) => (ticked = toggled(files, ticked, file.path, event.currentTarget.checked))} />
                <code>{file.path}</code>
                <span class="muted">{formatBytes(file.size, language())}</span>
              </label>
            {:else}
              <span class="left">
                <code>{file.path}</code>
                <span class="warn">{t(("chat.derived_" + (file.offered ? "unchanged" : file.state)) as "chat.derived_changed")}</span>
              </span>
            {/if}
          </li>
        {/each}
      </ul>
      <p class="muted">{t("chat.derived_trash_note")}</p>
    </section>
  {/if}
  <div class="actions">
    <button type="button" class="button" bind:this={cancelButton} onclick={oncancel}>{t("chat.cancel")}</button>
    <button type="button" class="button danger confirm-delete" onclick={() => onconfirm(toTrash(files, ticked))}>
      {count ? t("chat.delete_and_trash", count) : t("chat.delete")}
    </button>
  </div>
</div>

<style>
  .backdrop {
    position: fixed;
    inset: 0;
    z-index: 20;
    background: var(--color-scrim);
  }

  .dialog {
    position: fixed;
    top: 12vh;
    left: 50%;
    z-index: 21;
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
    width: min(34rem, calc(100% - 2 * var(--space-4)));
    max-height: 76vh;
    transform: translateX(-50%);
    padding: var(--space-4);
    overflow: auto;
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
    box-shadow: var(--shadow-3);
  }

  h2,
  h3,
  p {
    margin: 0;
  }

  h3 {
    font-size: var(--text-md);
  }

  ul {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    max-height: 30vh;
    position: relative; /* the positioned texts inside (hidden for the eyes) scroll with it, never lengthen an outer area */
    overflow: auto;
    margin: var(--space-2) 0;
    padding: 0;
    list-style: none;
  }

  /* A file on one row: the box, the path (which breaks anywhere when it is long) and the size; never the box alone on a line. */
  .file {
    display: grid;
    grid-template-columns: auto minmax(0, 1fr) auto;
    align-items: baseline;
    gap: var(--space-2);
  }

  .left {
    display: flex;
    flex-wrap: wrap;
    align-items: baseline;
    gap: var(--space-1) var(--space-2);
  }

  .name {
    overflow: hidden;
    font-weight: 600;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  code {
    font-family: var(--font-mono);
    overflow-wrap: anywhere;
  }

  .warn {
    padding: 0 var(--space-2);
    border-radius: var(--radius-pill);
    font-size: var(--text-xs);
    font-weight: 600;
    background: var(--color-warning-soft);
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .actions {
    display: flex;
    flex-wrap: wrap;
    justify-content: flex-end;
    gap: var(--space-2);
  }
</style>
