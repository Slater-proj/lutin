<script lang="ts">
  // The export and the import of a project (ADR 0029 point 5): one .zip with its settings, the names of its secrets, its permissions and its
  // memory (its decisions among it), never a file of its folder, a conversation or the value of a secret. The import goes into this project:
  // the file is checked first and what would change is shown, then it is imported; this project's own instructions and preset are kept, and
  // the permissions come in only when ticked. Both are for the machine itself (the server refuses a paired device).
  import { api, ApiError, download, upload } from "../lib/api";
  import { t, type MessageKey } from "../lib/messages";
  import type { Projects } from "../lib/types";

  let { id, name, canConfigure, onchanged }: { id: string; name: string; canConfigure: boolean; onchanged: (view: Projects) => void } = $props();

  type Taken = "set" | "identical" | "kept" | "none";
  type Report = {
    dry_run: boolean;
    name: string;
    exported: string;
    instructions: Taken;
    preset: Taken;
    secret_names: { added: string[] };
    permissions: { commands: string[]; edits: boolean; applied: boolean };
    memory: { would_import: number; imported: number; identical: number; conflicts: unknown[]; refused: unknown[] };
  };

  let file = $state<File | null>(null);
  let input = $state<HTMLInputElement | null>(null);
  let report = $state<Report | null>(null);
  let withPermissions = $state(false);
  let busy = $state(false);
  let problem = $state("");
  let notice = $state("");

  const base = () => `/projects/${encodeURIComponent(id)}`;

  async function act(action: () => Promise<void>): Promise<void> {
    busy = true;
    problem = notice = "";
    try {
      await action();
    } catch (cause) {
      problem = cause instanceof ApiError ? cause.message || t("error.generic", cause.code) : t("error.generic", String(cause));
    } finally {
      busy = false;
    }
  }

  const exportIt = () => act(() => download(`${base()}/export`, "lutin-project.zip"));

  function choose(event: Event & { currentTarget: HTMLInputElement }): void {
    file = event.currentTarget.files?.[0] ?? null;
    report = null;
    withPermissions = false;
  }

  const check = () =>
    act(async () => {
      if (file) report = await upload<Report>(`${base()}/import?dry_run=1`, file);
    });

  const importIt = () =>
    act(async () => {
      if (!file) return;
      const done = await upload<Report>(`${base()}/import?dry_run=0&permissions=${withPermissions ? 1 : 0}`, file);
      notice = t("ptransfer.done", done.memory.imported, done.memory.identical);
      report = null;
      file = null;
      if (input) input.value = "";
      onchanged(await api<Projects>("GET", "/projects"));
    });
</script>

<section class="ptransfer" aria-labelledby="ptransfer-title">
  <h3 id="ptransfer-title">{t("ptransfer.title")}</h3>
  <div class="body">
    <p class="muted">{t("ptransfer.intro")}</p>
    {#if canConfigure}
      <div class="row">
        <button type="button" class="button" disabled={busy} onclick={exportIt}>{t("ptransfer.export")}<span class="visually-hidden"> {name}</span></button>
      </div>
      <label class="field" for={"ptransfer-file-" + id}>{t("ptransfer.file")}</label>
      <input id={"ptransfer-file-" + id} type="file" accept=".zip,application/zip" disabled={busy} bind:this={input} onchange={choose} />
      <div class="row">
        <button type="button" class="button" disabled={busy || !file} onclick={check}>{t("ptransfer.check")}</button>
      </div>
      {#if report}
        <div class="report" role="region" aria-label={t("ptransfer.report")}>
          <p><strong>{t("ptransfer.from", report.name, report.exported)}</strong></p>
          <ul>
            <li>{t(("ptransfer.instructions." + report.instructions) as MessageKey)}</li>
            <li>{t(("ptransfer.preset." + report.preset) as MessageKey)}</li>
            <li>{t("ptransfer.memory", report.memory.would_import, report.memory.identical, report.memory.conflicts.length)}</li>
            {#if report.secret_names.added.length}<li>{t("ptransfer.secrets", report.secret_names.added.join(", "))}</li>{/if}
          </ul>
          {#if report.permissions.commands.length || report.permissions.edits}
            <label class="inline">
              <input type="checkbox" bind:checked={withPermissions} disabled={busy} />
              {t("ptransfer.permissions", report.permissions.commands.join(", ") || "—")}{#if report.permissions.edits}{" " + t("ptransfer.permissions_edits")}{/if}
            </label>
          {/if}
          <div class="row">
            <button type="button" class="button primary" disabled={busy} onclick={importIt}>{t("ptransfer.import")}</button>
          </div>
        </div>
      {/if}
    {:else}
      <p class="muted">{t("devices.only_here")}</p>
    {/if}
    {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
    {#if notice}<p class="done" role="status">{notice}</p>{/if}
  </div>
</section>

<style>
  .ptransfer {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
    padding: var(--space-4);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
  }

  h3 {
    margin: 0;
    font-size: var(--text-md);
  }

  .body,
  .report {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
  }

  .report {
    padding: var(--space-3);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
  }

  .row {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
    align-items: center;
  }

  ul,
  p {
    margin: 0;
  }

  ul {
    padding-left: var(--space-4);
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }
</style>
