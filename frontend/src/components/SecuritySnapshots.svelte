<script lang="ts">
  // The snapshots of the security overview (V2 EXECUTION-007): those of each folder (GET /snapshots), what changed in the folder since one
  // (GET /snapshots/{id}/changes) and the restore of the whole folder, after a confirmation. Restoring needs the configurator right: a
  // session without it only reads, and is told so. What a restore replaces or removes goes to the trash first, as the confirmation says.
  import { onMount } from "svelte";
  import { api } from "../lib/api";
  import { formatBytes } from "../lib/format";
  import { changeCount, snapshotsByFolder, type Snapshot } from "../lib/recovery";
  import { language, t, type MessageKey } from "../lib/messages";
  import { explainError } from "../lib/session_rights";

  type Changes = { id: string; added: string[]; changed: string[]; deleted: string[] };

  let { configure, onrestored }: { configure: boolean; onrestored?: () => void } = $props();

  let snapshots = $state<Snapshot[] | null>(null);
  let perFolder = $state(0);
  let compared = $state<Changes | null>(null);
  let asking = $state<string | null>(null);
  let busy = $state(false);
  let notice = $state("");
  let problem = $state("");

  const lang = language();
  const moment = (seconds: number): string => new Date(seconds * 1000).toLocaleString(lang, { dateStyle: "medium", timeStyle: "short" });
  const groups = $derived(snapshots ? snapshotsByFolder(snapshots) : []);

  async function load(): Promise<void> {
    try {
      const answer = await api<{ snapshots: Snapshot[]; max_per_folder: number }>("GET", "/snapshots");
      snapshots = answer.snapshots;
      perFolder = answer.max_per_folder;
    } catch (cause) {
      problem = explainError(cause);
    }
  }

  async function compare(snapshot: Snapshot): Promise<void> {
    busy = true;
    problem = notice = "";
    try {
      compared = await api<Changes>("GET", `/snapshots/${snapshot.id}/changes`);
    } catch (cause) {
      problem = explainError(cause);
    }
    busy = false;
  }

  async function restore(snapshot: Snapshot): Promise<void> {
    busy = true;
    problem = notice = "";
    try {
      const done = await api<{ restored: string[]; removed: string[]; refused: string[] }>("POST", `/snapshots/${snapshot.id}/restore`, {});
      notice = t("sec.snap_restored", done.restored.length, done.removed.length) + (done.refused.length > 0 ? " " + t("sec.snap_refused", done.refused.length) : "");
      asking = null;
      compared = null;
      onrestored?.(); // what the restore replaced went to the trash: the trash above shows it
    } catch (cause) {
      problem = explainError(cause);
    }
    busy = false;
  }

  onMount(() => void load());
</script>

<div class="snapshots" data-testid="snapshots">
  {#if snapshots === null}
    {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  {:else}
    {#if snapshots.length === 0}
      <p>{t("sec.snap_none")}</p>
    {/if}
    {#each groups as group (group.folder)}
      <section class="folder" aria-label={group.folder}>
        <p><strong class="path">{group.folder}</strong></p>
        <ul class="plain">
          {#each group.snapshots as snapshot (snapshot.id)}
            <li>
              <p>{snapshot.label || t(("sec.snap_reason." + snapshot.reason) as MessageKey)} · {moment(snapshot.taken)}</p>
              <p class="muted">{t("sec.snap_size", snapshot.files, formatBytes(snapshot.bytes, lang))}{snapshot.partial ? " · " + t("sec.snap_partial") : ""}</p>
              <p class="actions">
                <button type="button" class="button quiet" disabled={busy} onclick={() => compare(snapshot)}>{t("sec.snap_changes")}</button>
                {#if configure && asking !== snapshot.id}
                  <button type="button" class="button" disabled={busy} onclick={() => (asking = snapshot.id)}>{t("sec.snap_restore")}</button>
                {/if}
              </p>
              {#if compared && compared.id === snapshot.id}
                <div class="compared">
                  {#if changeCount(compared) === 0}
                    <p>{t("sec.snap_same")}</p>
                  {:else}
                    <p>{t("sec.snap_diff", compared.added.length, compared.changed.length, compared.deleted.length)}</p>
                    <ul class="plain names">
                      {#each compared.changed as name (name)}<li class="muted">{t("sec.snap_changed", name)}</li>{/each}
                      {#each compared.deleted as name (name)}<li class="muted">{t("sec.snap_deleted", name)}</li>{/each}
                      {#each compared.added as name (name)}<li class="muted">{t("sec.snap_added", name)}</li>{/each}
                    </ul>
                  {/if}
                </div>
              {/if}
              {#if asking === snapshot.id}
                <div class="confirm" role="group" aria-label={t("sec.snap_restore")}>
                  <p>{t("sec.snap_confirm")}</p>
                  <div class="actions">
                    <button type="button" class="button danger" disabled={busy} onclick={() => restore(snapshot)}>{t("sec.snap_restore")}</button>
                    <button type="button" class="button" onclick={() => (asking = null)}>{t("chat.cancel")}</button>
                  </div>
                </div>
              {/if}
            </li>
          {/each}
        </ul>
      </section>
    {/each}
    <p class="muted">{t("sec.snap_bounds", perFolder)}</p>
    {#if !configure}<p class="muted">{t("sec.recovery_read_only")}</p>{/if}
    {#if notice}<p class="notice" role="status">{notice}</p>{/if}
    {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  {/if}
</div>

<style>
  .snapshots {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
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

  .path {
    overflow-wrap: anywhere;
  }

  .folder {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
  }

  .plain {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .names {
    max-height: 20vh;
    position: relative; /* the positioned texts inside (hidden for the eyes) scroll with it, never lengthen an outer area */
    overflow: auto;
    gap: 0;
    overflow-wrap: anywhere;
  }

  .compared {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
  }

  .actions {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
  }
</style>
