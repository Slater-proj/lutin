<script lang="ts">
  // The data update of a new version (docs/v2/MIGRATION_AND_ROLLBACK.md, rule 4): a database of 1.x waits for the person's agreement, which
  // this banner asks for, above every screen, from GET /data-migrations. Agreeing saves a backup first, then updates (POST /data-migrations);
  // « Later » keeps Lutin as version 1 until the next page. On a network share nothing is updated, and the banner says why.
  import { onMount } from "svelte";
  import { api, ApiError } from "../lib/api";
  import { t } from "../lib/messages";
  import type { Status } from "../lib/types";

  type Pending = { name: string; version: number; adds: string; reads: string };
  type Migrations = { version: number; latest: number; pending: Pending[]; network_share: boolean };

  let { status }: { status: Status | null } = $props();

  let migrations = $state<Migrations | null>(null);
  let later = $state(false);
  let busy = $state(false);
  let problem = $state("");
  let done = $state("");

  const canAgree = $derived(!!status?.access.can_configure);

  onMount(() => {
    void api<Migrations>("GET", "/data-migrations").then((read) => (migrations = read), () => undefined);
  });

  async function agree(): Promise<void> {
    busy = true;
    problem = "";
    try {
      const answer = await api<{ done: string[]; backup: string | null }>("POST", "/data-migrations", {});
      done = t("migration.done", answer.done.join(", "), answer.backup ?? "");
      migrations = await api<Migrations>("GET", "/data-migrations");
    } catch (cause) {
      problem = cause instanceof ApiError && cause.message ? cause.message : t("error.generic", cause instanceof ApiError ? cause.code : String(cause));
    }
    busy = false;
  }
</script>

{#if done}
  <section class="lutin-banner data-migration" aria-label={t("migration.title")}>
    <p role="status">{done}</p>
    <div class="actions"><button type="button" class="button" onclick={() => (done = "")}>{t("migration.close")}</button></div>
  </section>
{:else if migrations && migrations.pending.length && !later}
  <section class="lutin-banner data-migration" aria-label={t("migration.title")}>
    <p>{t("migration.banner", migrations.pending.map((entry) => entry.name).join(", "))}</p>
    <ul>
      {#each migrations.pending as entry (entry.name)}<li>{entry.adds}</li>{/each}
    </ul>
    {#if migrations.network_share}
      <p class="warn">{t("migration.network_share")}</p>
    {:else if !canAgree}
      <p>{t("migration.not_here")}</p>
    {/if}
    {#if problem}<p class="warn" role="alert">{problem}</p>{/if}
    <div class="actions">
      {#if canAgree && !migrations.network_share}
        <button type="button" class="button primary" disabled={busy} onclick={agree}>{busy ? t("migration.running") : t("migration.agree")}</button>
      {/if}
      <button type="button" class="button" disabled={busy} onclick={() => (later = true)}>{t("migration.later")}</button>
    </div>
  </section>
{/if}
