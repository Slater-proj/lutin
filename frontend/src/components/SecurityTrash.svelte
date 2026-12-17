<script lang="ts">
  // The trash of the security overview (V2 SECURITY-004): the files Lutin's own tools deleted (GET /trash), put back to their place one by one
  // or all removed for good. Restoring and emptying need the configurator right: a session without it only reads, and is told so.
  import { onMount } from "svelte";
  import { api } from "../lib/api";
  import { formatBytes } from "../lib/format";
  import { trashBytes, type TrashItem } from "../lib/recovery";
  import { language, t, type MessageKey } from "../lib/messages";
  import { explainError } from "../lib/session_rights";

  // The reasons the server writes (trash.put callers); anything else reads as a plain « put away ».
  const TRASH_REASONS = ["undo", "merge", "snapshot", "conversation"];

  let { configure }: { configure: boolean } = $props();

  let items = $state<TrashItem[] | null>(null);
  let maxBytes = $state(0);
  let maxDays = $state(0);
  let asking = $state(false);
  let busy = $state(false);
  let notice = $state("");
  let problem = $state("");

  const lang = language();
  const moment = (seconds: number): string => new Date(seconds * 1000).toLocaleString(lang, { dateStyle: "medium", timeStyle: "short" });

  async function load(): Promise<void> {
    try {
      const answer = await api<{ items: TrashItem[]; max_bytes: number; max_days: number }>("GET", "/trash");
      items = answer.items;
      maxBytes = answer.max_bytes;
      maxDays = answer.max_days;
    } catch (cause) {
      problem = explainError(cause);
    }
  }

  async function restore(item: TrashItem): Promise<void> {
    busy = true;
    problem = notice = "";
    try {
      await api("POST", `/trash/${item.id}/restore`, {});
      notice = t("sec.trash_restored", item.path);
      await load();
    } catch (cause) {
      problem = explainError(cause);
    }
    busy = false;
  }

  async function empty(): Promise<void> {
    busy = true;
    problem = notice = "";
    try {
      const answer = await api<{ removed: number }>("DELETE", "/trash");
      notice = t("sec.trash_emptied", answer.removed);
      asking = false;
      await load();
    } catch (cause) {
      problem = explainError(cause);
    }
    busy = false;
  }

  onMount(() => void load());
</script>

<div class="trash" data-testid="trash">
  {#if items === null}
    {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  {:else}
    {#if items.length === 0}
      <p>{t("sec.trash_none")}</p>
    {:else}
      <p>{t("sec.trash_count", items.length, formatBytes(trashBytes(items), lang))}</p>
      <ul class="plain" aria-label={t("sec.trash")}>
        {#each items as item (item.id)}
          <li>
            <p><strong class="path">{item.path}</strong></p>
            <p class="muted">{formatBytes(item.size, lang)} · {moment(item.deleted)} · {t(TRASH_REASONS.includes(item.reason) ? (("sec.trash_reason." + item.reason) as MessageKey) : "sec.trash_reason.other")}</p>
            {#if item.occupied}<p class="warn">{t("sec.trash_occupied")}</p>{/if}
            {#if configure}
              <p><button type="button" class="button" disabled={busy || item.occupied} onclick={() => restore(item)}>{t("sec.trash_restore")}</button></p>
            {/if}
          </li>
        {/each}
      </ul>
    {/if}
    <p class="muted">{t("sec.trash_bounds", formatBytes(maxBytes, lang), maxDays)}</p>
    {#if configure && items.length > 0}
      {#if asking}
        <div class="confirm" role="group" aria-label={t("sec.trash_empty")}>
          <p>{t("sec.trash_confirm", items.length)}</p>
          <div class="actions">
            <button type="button" class="button danger" disabled={busy} onclick={empty}>{t("sec.trash_empty")}</button>
            <button type="button" class="button" onclick={() => (asking = false)}>{t("chat.cancel")}</button>
          </div>
        </div>
      {:else}
        <p><button type="button" class="button quiet" disabled={busy} onclick={() => (asking = true)}>{t("sec.trash_empty")}</button></p>
      {/if}
    {:else if !configure}
      <p class="muted">{t("sec.recovery_read_only")}</p>
    {/if}
    {#if notice}<p class="notice" role="status">{notice}</p>{/if}
    {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  {/if}
</div>

<style>
  .trash {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
  }

  p {
    margin: 0;
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .problem {
    color: var(--color-danger);
  }

  .warn {
    font-weight: 600;
  }

  .path {
    overflow-wrap: anywhere;
  }

  .plain {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    max-height: 40vh;
    position: relative; /* the positioned texts inside (hidden for the eyes) scroll with it, never lengthen an outer area */
    overflow: auto;
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .actions {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
  }
</style>
