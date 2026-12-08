<script lang="ts">
  // Bringing a history in: the data export of ChatGPT or Claude (the conversations.json, or the .zip as it was sent). The server reads it; this block says what the file
  // holds first, then writes it after a second click. Nothing is sent anywhere, and a conversation already imported is never overwritten.
  import { ApiError, upload } from "../lib/api";
  import { importQuery, newestOf, sourceNames } from "../lib/history_import";
  import { t } from "../lib/messages";

  type Seen = { sources: string[]; conversations: number; messages: number; empty: number; oldest: string; newest: string };
  type Done = { imported: number; already: number; empty: number; cut: number; sources: string[] };

  let { ondone }: { ondone?: (done: Done) => void } = $props();

  let file = $state<File | null>(null);
  let seen = $state<Seen | null>(null);
  let newest = $state("");
  let done = $state<Done | null>(null);
  let problem = $state("");
  let busy = $state(false);

  function explain(cause: unknown): string {
    if (cause instanceof ApiError) return cause.message || (cause.code === "unreachable" ? t("error.unreachable") : t("error.generic", cause.code));
    return t("error.generic", String(cause));
  }

  async function choose(event: Event): Promise<void> {
    const picked = (event.currentTarget as HTMLInputElement).files?.[0] ?? null;
    file = picked;
    seen = null;
    done = null;
    problem = "";
    if (!picked || busy) return;
    busy = true;
    try {
      seen = await upload<Seen>("/conversations/import?preview=1", picked);
    } catch (cause) {
      problem = explain(cause);
    }
    busy = false;
  }

  async function bring(): Promise<void> {
    if (!file || busy) return;
    busy = true;
    problem = "";
    try {
      done = await upload<Done>("/conversations/import" + importQuery(newestOf(newest)), file);
      seen = null;
      ondone?.(done);
    } catch (cause) {
      problem = explain(cause);
    }
    busy = false;
  }
</script>

<section class="history-import" aria-labelledby="history-title">
  <h2 id="history-title">{t("history.title")}</h2>
  <p class="muted">{t("history.intro")}</p>
  {#if problem}<p class="history-problem" role="alert">{problem}</p>{/if}
  <label for="history-file">{t("history.file")}</label>
  <input id="history-file" type="file" accept=".json,.zip,application/json,application/zip" disabled={busy} onchange={choose} />
  {#if seen}
    <div class="result" role="group" aria-label={t("history.found_label")}>
      <p><strong>{t("history.found", seen.conversations, seen.messages, sourceNames(seen.sources))}</strong>
        {#if seen.oldest}{t("history.range", seen.oldest, seen.newest)}{/if}
        {#if seen.empty}{t("history.empty", seen.empty)}{/if}</p>
      <label for="history-newest">{t("history.newest")}</label>
      <input id="history-newest" type="text" inputmode="numeric" bind:value={newest} autocomplete="off" placeholder={t("history.newest_all")} />
      <p class="muted">{t("history.safe")}</p>
      <div class="actions"><button type="button" class="button primary" disabled={busy || seen.conversations === 0} onclick={bring}>{t("history.bring")}</button></div>
    </div>
  {/if}
  {#if done}
    <p class="history-done" role="status">{t("history.done", done.imported, done.already)}{#if done.cut}{" "}{t("history.cut", done.cut)}{/if} <a href="#/chat">{t("history.open")}</a></p>
  {/if}
</section>

<style>
  .history-import,
  .result {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
  }

  .history-import {
    padding: var(--space-4);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
  }

  h2,
  p {
    margin: 0;
  }

  h2 {
    font-size: var(--text-lg); /* like the other blocks of the Projects screen */
  }

  .muted {
    color: var(--color-text-muted);
  }

  .actions {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
  }

  label {
    font-weight: 600;
  }

  input[type="text"] {
    max-width: 14rem;
    min-height: var(--target);
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-md);
    background: var(--color-bg);
    color: var(--color-text);
    font: inherit;
  }

  input[type="file"] {
    max-width: 100%;
    font: inherit;
  }

  .history-problem {
    color: var(--color-danger);
    font-size: var(--text-sm);
  }

  .history-done {
    color: var(--color-accent-text);
    font-size: var(--text-sm);
  }
</style>
