<script lang="ts">
  // Export and import of a memory (V2 UI-002, MEMORY-018). Export (GET /memory-export) is for any session: the file is made by the server, which
  // leaves out a note that holds a secret and says how many. Import (POST /memory-import) is for a session with the configurator right, in two
  // steps: a dry run first, which says what would come in, what is identical and what conflicts (a conflict is never overwritten); then a
  // second click brings in the new notes. A file that is not a memory export, or was altered, is refused by the server with its sentence.
  import { onMount } from "svelte";
  import { api, apiRaw } from "../lib/api";
  import { t, type MessageKey } from "../lib/messages";
  import { loadRights, may } from "../lib/rights.svelte";
  import { explainError } from "../lib/session_rights";
  import { exportName, importBody, parseBundle, saveText, wordOr, type ImportReport } from "../lib/memory_tools";

  let { changed = () => undefined }: { changed?: () => void | Promise<void> } = $props();

  type Projects = { projects: { id: string; name: string }[] };
  let projects = $state<{ id: string; name: string }[]>([]);
  let project = $state("");
  const allowed = $derived(may());
  let bundle = $state<string | null>(null); // the text of the chosen file, as it is
  let report = $state<ImportReport | null>(null);
  let confirming = $state(false);
  let busy = $state(false);
  let problem = $state("");
  let notice = $state("");

  async function act(action: () => Promise<void>): Promise<void> {
    if (busy) return;
    busy = true;
    problem = "";
    notice = "";
    try {
      await action();
    } catch (cause) {
      problem = explainError(cause);
    }
    busy = false;
  }

  const exportMemory = (): Promise<void> =>
    act(async () => {
      // the file is the text the server wrote, byte for byte: it carries a hash that covers its numbers
      const text = await apiRaw("GET", "/memory-export" + (project ? "?project=" + encodeURIComponent(project) : ""));
      const made = JSON.parse(text) as { exported: string; memories: unknown[]; secrets_left_out: number };
      const name = exportName(made.exported, project);
      saveText(name, text);
      const left = Number(made.secrets_left_out) || 0;
      notice = t("mtools.exported", made.memories.length, name, left);
    });

  async function choose(event: Event & { currentTarget: HTMLInputElement }): Promise<void> {
    const file = event.currentTarget.files?.[0];
    bundle = null;
    report = null;
    confirming = false;
    problem = "";
    notice = "";
    if (!file) return;
    const parsed = parseBundle(await file.text());
    if ("error" in parsed) problem = t(("mtools.import_bad." + parsed.error) as MessageKey);
    else bundle = parsed.text;
  }

  const check = (): Promise<void> =>
    act(async () => {
      report = JSON.parse(await apiRaw("POST", "/memory-import", importBody(bundle ?? "{}", true))) as ImportReport;
      confirming = false;
    });

  const bringIn = (): Promise<void> =>
    act(async () => {
      const done = JSON.parse(await apiRaw("POST", "/memory-import", importBody(bundle ?? "{}", false))) as ImportReport;
      notice = t("mtools.imported", done.imported);
      report = null;
      bundle = null;
      confirming = false;
      await changed();
    });

  onMount(() => {
    void loadRights();
    api<Projects>("GET", "/projects").then((answer) => (projects = answer.projects), () => undefined);
  });
</script>

<section class="transfer" aria-labelledby="mtools-transfer">
  <h2 id="mtools-transfer">{t("mtools.transfer.title")}</h2>
  <p class="muted">{t("mtools.transfer.help")}</p>
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  <p class="notice" role="status">{notice}</p>

  <div class="row">
    <label for="mtools-export-of">{t("mtools.export_of")}</label>
    <select id="mtools-export-of" bind:value={project}>
      <option value="">{t("mtools.export_mine")}</option>
      {#each projects as entry (entry.id)}<option value={entry.id}>{entry.name}</option>{/each}
    </select>
    <button type="button" class="button" disabled={busy} onclick={exportMemory}>{t("mtools.export")}</button>
  </div>

  {#if !allowed}
    <p class="muted">{t("mtools.import_read_only")}</p>
  {:else}
    <div class="row">
      <label for="mtools-import-file">{t("mtools.import_file")}</label>
      <input id="mtools-import-file" type="file" accept=".json,application/json" onchange={choose} />
      <button type="button" class="button" disabled={busy || !bundle} onclick={check}>{t("mtools.import_check")}</button>
    </div>
    {#if report}
      <ul class="plain" aria-label={t("mtools.import_check")}>
        <li>{t("mtools.r.new", report.would_import)}</li>
        <li>{t("mtools.r.identical", report.identical)}</li>
        <li>{t("mtools.r.same_text", report.same_text.length)}</li>
        <li>{t("mtools.r.conflicts", report.conflicts.length)}
          {#if report.conflicts.length > 0}
            <ul class="plain">{#each report.conflicts as conflict (conflict.memory)}<li class="muted"><code>{conflict.memory}</code> : {wordOr("mtools.conflict.", conflict.reason)}</li>{/each}</ul>
          {/if}
        </li>
        <li>{t("mtools.r.refused", report.refused.length)}
          {#if report.refused.length > 0}
            <ul class="plain">{#each report.refused as refused, index (index)}<li class="muted"><code>{refused.memory ?? "?"}</code> : {refused.reason}</li>{/each}</ul>
          {/if}
        </li>
      </ul>
      {#if report.would_import === 0}
        <p class="muted">{t("mtools.import_nothing")}</p>
      {:else if confirming}
        <p class="confirm" role="group" aria-label={t("mtools.import_confirm", report.would_import)}>
          <span>{t("mtools.import_confirm", report.would_import)}</span>
          <button type="button" class="button danger" disabled={busy} onclick={bringIn}>{t("mtools.import_yes")}</button>
          <button type="button" class="button" onclick={() => (confirming = false)}>{t("chat.cancel")}</button>
        </p>
      {:else}
        <button type="button" class="button" disabled={busy} onclick={() => (confirming = true)}>{t("mtools.import_run", report.would_import)}</button>
      {/if}
    {/if}
  {/if}
</section>

<style>
  .transfer {
    position: relative; /* the positioned texts inside (hidden for the eyes) scroll with it, never lengthen an outer area */
  }

  h2 {
    margin: 0;
    font-size: var(--text-lg);
  }

  p {
    margin: var(--space-2) 0 0;
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .problem {
    color: var(--color-danger);
  }

  .plain {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    margin: var(--space-1) 0 0;
    padding: 0;
    list-style: none;
  }

  .row {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
    align-items: center;
    margin-top: var(--space-2);
  }
</style>
