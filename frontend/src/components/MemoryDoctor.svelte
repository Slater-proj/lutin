<script lang="ts">
  // The memory check-up (V2 UI-002, MEMORY-016): GET /memory-doctor says what is repeated, contradictory, expired or broken and what the doctor
  // offers to forget. Running the plan is for a session with the configurator right (even the preview: the buttons are not drawn otherwise, a
  // sentence says why). Three steps, never fewer: choose the notes, see the diff (a dry run: nothing changes), then confirm; a backup is made by
  // the server first and can be gone back to. Everything shown is what the server answered.
  import { formatMoment } from "../lib/format";
  import { onMount } from "svelte";
  import Icon from "./Icon.svelte";
  import { api } from "../lib/api";
  import { language, t, type MessageKey } from "../lib/messages";
  import { loadRights, may } from "../lib/rights.svelte";
  import { explainError } from "../lib/session_rights";
  import { textsOf, wordOr, type ApplyReport, type Doctor } from "../lib/memory_tools";

  let { changed = () => undefined }: { changed?: () => void | Promise<void> } = $props();

  let doctor = $state<Doctor | null>(null);
  const allowed = $derived(may());
  let chosen = $state<string[]>([]);
  let preview = $state<ApplyReport | null>(null);
  let confirming = $state(false);
  let rollingBack = $state("");
  let busy = $state(false);
  let problem = $state("");
  let notice = $state("");

  const texts = $derived(doctor ? textsOf(doctor.diagnosis) : {});
  const COUNTS = ["duplicates", "contradictions", "broken_references", "unused", "stale", "without_provenance"] as const;
  const found = $derived(COUNTS.filter((name) => (doctor?.diagnosis.counts[name] ?? 0) > 0));

  async function load(): Promise<void> {
    try {
      doctor = await api<Doctor>("GET", "/memory-doctor");
      const ids = new Set(doctor.plan.operations.map((operation) => operation.id));
      chosen = chosen.filter((id) => ids.has(id));
    } catch (cause) {
      problem = explainError(cause);
    }
  }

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

  const choose = (id: string, on: boolean): void => {
    chosen = on ? [...chosen, id] : chosen.filter((other) => other !== id);
    preview = null;
    confirming = false;
  };

  const look = (): Promise<void> =>
    act(async () => {
      preview = await api<ApplyReport>("POST", "/memory-doctor/apply", { operations: chosen, dry_run: true });
      confirming = false;
    });

  const apply = (): Promise<void> =>
    act(async () => {
      const done = await api<ApplyReport>("POST", "/memory-doctor/apply", { operations: chosen, dry_run: false });
      notice = t("mtools.applied", done.applied.length, done.backup ?? "—");
      preview = null;
      confirming = false;
      chosen = [];
      await load();
      await changed();
    });

  const rollBack = (name: string): Promise<void> =>
    act(async () => {
      const done = await api<{ restored: unknown[]; missing: unknown[] }>("POST", "/memory-doctor/rollback", { backup: name });
      notice = t("mtools.rolled_back", done.restored.length, done.missing.length);
      rollingBack = "";
      await load();
      await changed();
    });

  onMount(() => {
    void load();
    void loadRights();
  });
</script>

<section class="doctor" aria-labelledby="mtools-doctor">
  <h2 id="mtools-doctor">{t("mtools.doctor.title")}</h2>
  <p class="muted">{t("mtools.doctor.help")}</p>
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  <p class="notice" role="status">{notice}</p>
  {#if doctor === null}
    {#if !problem}<p class="muted">{t("diag.loading")}</p>{/if}
  {:else}
    {@const size = doctor.diagnosis.size}
    <p>{t("mtools.doctor.size", size.active, size.forgotten, size.versions)}</p>
    {#if doctor.diagnosis.always_loaded}
      <p class="muted">{t("mtools.doctor.always", doctor.diagnosis.always_loaded.notes_shown, doctor.diagnosis.always_loaded.notes_total, doctor.diagnosis.always_loaded.tokens)}</p>
    {/if}
    <!-- only what was found: eight lines of « 0 » said less than one sentence -->
    {#if found.length === 0}
      <p class="fine"><Icon name="check" size={18} />{t("mtools.plan_none")}</p>
    {:else}
      <ul class="plain">
        {#each found as name (name)}<li>{t(("mtools.c." + name) as MessageKey, doctor.diagnosis.counts[name])}</li>{/each}
      </ul>
    {/if}

    {#if doctor.plan.operations.length === 0}
      {#if found.length}<p class="muted">{t("mtools.plan_nothing")}</p>{/if}
    {:else}
      <h3>{t("mtools.plan_title")}</h3>
      {#if !allowed}<p class="muted">{t("mtools.read_only")}</p>{/if}
      <ul class="plain" aria-label={t("mtools.plan_title")}>
        {#each doctor.plan.operations as operation (operation.id)}
          <li>
            <label class="pick">
              <input type="checkbox" disabled={!allowed || busy} checked={chosen.includes(operation.id)} onchange={(event) => choose(operation.id, event.currentTarget.checked)} />
              <span>
                {texts[operation.memory] ?? operation.memory}
                <span class="muted">({wordOr("mtools.why.", operation.why)}{#if operation.keep}; {t("mtools.keep", texts[operation.keep] ?? operation.keep)}{/if})</span>
              </span>
            </label>
          </li>
        {/each}
      </ul>
      {#if allowed}
        <div class="row">
          <button type="button" class="button quiet" disabled={busy} onclick={() => { chosen = doctor?.plan.operations.map((operation) => operation.id) ?? []; preview = null; confirming = false; }}>{t("mtools.select_all")}</button>
          <button type="button" class="button quiet" disabled={busy || chosen.length === 0} onclick={() => { chosen = []; preview = null; confirming = false; }}>{t("mtools.select_none")}</button>
          <button type="button" class="button" disabled={busy || chosen.length === 0} onclick={look}>{t("mtools.preview")}</button>
        </div>
      {/if}
      {#if preview}
        <h3 id="mtools-diff">{t("mtools.diff_title")}</h3>
        <ul class="plain" aria-labelledby="mtools-diff">
          {#each preview.diff as item (item.operation)}
            <li>{t("mtools.diff_line", item.before.version, item.after.version, item.before.text)}<span class="muted"> ({wordOr("mtools.why.", item.why)}{#if item.keep}; {t("mtools.keep", item.keep.text)}{/if})</span></li>
          {/each}
        </ul>
        {#if confirming}
          <p class="confirm" role="group" aria-label={t("mtools.apply_confirm", preview.diff.length)}>
            <span>{t("mtools.apply_confirm", preview.diff.length)}</span>
            <button type="button" class="button danger" disabled={busy} onclick={apply}>{t("mtools.apply_yes")}</button>
            <button type="button" class="button" onclick={() => (confirming = false)}>{t("chat.cancel")}</button>
          </p>
        {:else}
          <button type="button" class="button" disabled={busy || preview.diff.length === 0} onclick={() => (confirming = true)}>{t("mtools.apply", preview.diff.length)}</button>
        {/if}
      {/if}
    {/if}

    {#if doctor.plan.review.length > 0}
      <h3>{t("mtools.review_title")}</h3>
      <ul class="plain">
        {#each doctor.plan.review as item, index (index)}
          <li>
            {item.summary ?? item.why ?? ""}
            {#if item.details}<ul class="plain">{#each item.details as detail (detail.id)}<li class="muted">{detail.text}</li>{/each}</ul>{:else if item.text}<span class="muted"> {item.text}</span>{/if}
          </li>
        {/each}
      </ul>
    {/if}

    <h3>{t("mtools.backups_title")}</h3>
    {#if doctor.backups.length === 0}
      <p class="muted">{t("mtools.backups_none")}</p>
    {:else}
      <ul class="plain">
        {#each doctor.backups as backup (backup.name)}
          <li class="row">
            <span>{backup.damaged ? t("mtools.backup_damaged") + " · " + backup.name : t("mtools.backup_line", formatMoment(backup.created, language()), backup.memories)}</span>
            {#if allowed && !backup.damaged}
              {#if rollingBack === backup.name}
                <span class="confirm" role="group" aria-label={t("mtools.rollback_confirm", backup.name)}>
                  <span>{t("mtools.rollback_confirm", backup.name)}</span>
                  <button type="button" class="button danger" disabled={busy} onclick={() => rollBack(backup.name)}>{t("mtools.rollback_yes")}</button>
                  <button type="button" class="button" onclick={() => (rollingBack = "")}>{t("chat.cancel")}</button>
                </span>
              {:else}
                <button type="button" class="button quiet" disabled={busy} onclick={() => (rollingBack = backup.name)}>{t("mtools.rollback")}<span class="visually-hidden"> {backup.name}</span></button>
              {/if}
            {/if}
          </li>
        {/each}
      </ul>
    {/if}
  {/if}
</section>

<style>
  .doctor {
    position: relative; /* the positioned texts inside (hidden for the eyes) scroll with it, never lengthen an outer area */
  }

  h2 {
    margin: 0;
    font-size: var(--text-lg);
  }

  h3 {
    font-size: var(--text-md);
  }

  .fine {
    display: flex;
    align-items: center;
    gap: var(--space-2);
  }

  .fine :global(svg) {
    color: var(--color-accent-text);
  }

  h3,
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
  }

  .pick {
    display: flex;
    gap: var(--space-2);
    align-items: baseline;
  }
</style>
