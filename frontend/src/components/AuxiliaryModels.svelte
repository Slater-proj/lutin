<script lang="ts">
  // « Models for side tasks » in the section « General » of Settings (V2 PROVIDER-003): one optional model per small function (progress sheet,
  // summaries and titles, web query, images, memory consolidation, curation, judging, ranking, extraction). A name alone is a model of the engine in
  // use; « engine:model » names another engine (a local one when the main engine is remote). Empty: the general model of « Answers », then the model
  // in use, which also answers when the auxiliary one cannot. Each box is kept as soon as it is changed.
  import { onMount } from "svelte";
  import { api, ApiError } from "../lib/api";
  import { t, type MessageKey } from "../lib/messages";
  import { AUX_IN_USE, entriesOf, isValidEntry, withEntry, type AuxFunction, type AuxModels } from "../lib/auxiliary_models";

  let entries = $state<AuxModels | null>(null);
  let problem = $state("");
  let saved = $state(false);
  let timer: ReturnType<typeof setTimeout> | undefined;

  function explain(cause: unknown): string {
    if (cause instanceof ApiError) return cause.message || (cause.code === "unreachable" ? t("error.unreachable") : t("error.generic", cause.code));
    return t("error.generic", String(cause));
  }

  async function load(): Promise<void> {
    try {
      problem = "";
      entries = entriesOf((await api<Record<string, unknown>>("GET", "/settings")).auxiliary_models);
    } catch (cause) {
      problem = explain(cause);
    }
  }

  async function change(name: AuxFunction, event: Event): Promise<void> {
    const box = event.currentTarget as HTMLInputElement;
    if (!isValidEntry(box.value)) {
      problem = t("aux.invalid");
      box.value = entries?.[name] ?? ""; // the server would drop it: what is kept is shown again
      return;
    }
    const next = withEntry(entries ?? {}, name, box.value);
    try {
      problem = "";
      entries = entriesOf((await api<Record<string, unknown>>("PATCH", "/settings", { auxiliary_models: next })).auxiliary_models);
      saved = true;
      clearTimeout(timer);
      timer = setTimeout(() => (saved = false), 2500);
    } catch (cause) {
      problem = explain(cause);
      await load(); // what the server holds is what is shown again
    }
  }

  onMount(() => {
    void load();
    return () => clearTimeout(timer);
  });
</script>

<section class="aux" aria-labelledby="aux-title">
  <h2 id="aux-title">{t("aux.title")}</h2>
  <p class="muted">{t("aux.intro")}</p>
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  {#if entries}
    <div class="rows">
      {#each AUX_IN_USE as name (name)}
        <div class="row">
          <label for={"aux-" + name}>{t(("aux.f." + name) as MessageKey)}</label>
          <input id={"aux-" + name} type="text" value={entries[name] ?? ""} placeholder={t("aux.placeholder")} onchange={(event) => change(name, event)} aria-describedby={"aux-" + name + "-help"} />
          <p class="help muted" id={"aux-" + name + "-help"}>{t(("aux.h." + name) as MessageKey)}</p>
        </div>
      {/each}
    </div>
    <p class="status" role="status">{saved ? t("aux.saved") : ""}</p>
  {/if}
</section>

<style>
  .aux {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
  }

  h2,
  p {
    margin: 0;
  }

  h2 {
    font-size: var(--text-lg);
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .problem {
    color: var(--color-danger);
  }

  .rows {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
  }

  .row {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
  }

  .help {
    font-size: var(--text-sm);
  }

  .status {
    min-height: 1.2em;
    font-size: var(--text-sm);
  }
</style>
