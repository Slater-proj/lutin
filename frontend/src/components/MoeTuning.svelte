<script lang="ts">
  // « Trouver le meilleur réglage » (lutin.llamacpp_tuning, 2.1): for a mixture-of-experts model on llama.cpp, Lutin starts the server with a few
  // placements of the experts, measures each and proposes the fastest. Nothing is applied until the person clicks « Appliquer », which saves the
  // setting « experts on the processor » like the field above (`onapply`). Answers are refused with a message during the search; it can be stopped.
  import { onDestroy, onMount } from "svelte";
  import { api, ApiError } from "../lib/api";
  import { t } from "../lib/messages";
  import { tuningRows, type Tuning } from "../lib/moe_tuning";

  let { canConfigure, onapply }: { canConfigure: boolean; onapply: (layers: number) => void } = $props();

  let models = $state<string[]>([]); // only the models with experts: the search has nothing to do with the others
  let installed = $state(0);
  let model = $state("");
  let tuning = $state<Tuning | null>(null);
  let problem = $state("");
  let timer: ReturnType<typeof setTimeout> | null = null;
  let destroyed = false; // a read still in flight when the screen leaves must not arm the polling again

  const path = "/engines/llamacpp/tuning";

  async function read(): Promise<void> {
    tuning = await api<Tuning>("GET", path).catch(() => tuning);
    if (timer) clearTimeout(timer);
    timer = !destroyed && tuning?.state === "running" ? setTimeout(read, 1500) : null;
  }

  async function begin(): Promise<void> {
    problem = "";
    try {
      tuning = await api<Tuning>("POST", path, { model });
      void read();
    } catch (cause) {
      problem = cause instanceof ApiError && cause.message ? cause.message : t("error.generic", String(cause));
    }
  }

  async function halt(): Promise<void> {
    problem = "";
    try {
      tuning = await api<Tuning>("POST", path, { stop: true });
    } catch (cause) {
      problem = cause instanceof ApiError && cause.message ? cause.message : t("error.generic", String(cause)); // the search goes on: say why it was not stopped
    }
  }

  onMount(async () => {
    const listed = await api<{ models: { name: string; experts: boolean }[] }>("GET", "/engines/llamacpp/tuning/models").catch(() => ({ models: [] }));
    installed = listed.models.length;
    models = listed.models.filter((entry) => entry.experts).map((entry) => entry.name);
    model = models[0] ?? "";
    await read();
    if (tuning?.model && models.includes(tuning.model)) model = tuning.model;
  });

  onDestroy(() => {
    destroyed = true;
    if (timer) clearTimeout(timer);
  });

  const rows = $derived(tuning ? tuningRows(tuning) : []);
  const running = $derived(tuning?.state === "running");
</script>

<section class="moe-tuning" aria-labelledby="moe-tuning-title">
  <h5 id="moe-tuning-title">{t("moe.title")}</h5>
  <p class="help">{t("moe.help")}</p>
  {#if models.length}
    <div class="line">
      <label>{t("moe.model")}{" "}<select bind:value={model} disabled={running || !canConfigure}>{#each models as name (name)}<option value={name}>{name}</option>{/each}</select></label>
      {#if running}
        <button type="button" class="button" onclick={halt}>{t("moe.stop")}</button>
      {:else}
        <button type="button" class="button" disabled={!model || !canConfigure} onclick={begin}>{t("moe.start")}</button>
      {/if}
    </div>
  {:else}
    <p class="muted">{installed ? t("moe.no_experts") : t("moe.no_model")}</p>
  {/if}
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  {#if tuning && tuning.state !== "idle"}
    <p role="status">{running ? t("moe.running", tuning.model) : tuning.advice}</p>
    {#if rows.length}
      <div class="scroll"><table>
        <thead><tr><th scope="col">{t("moe.setting")}</th><th scope="col">{t("moe.speed")}</th></tr></thead>
        <tbody>
          {#each rows as row (row.layers)}
            <tr class:best={row.best}><td>{row.label}</td><td>{row.result}</td></tr>
          {/each}
        </tbody>
      </table></div>
    {/if}
    {#if !running && tuning.best !== null && canConfigure}
      <button type="button" class="button primary" onclick={() => onapply(tuning!.best!)}>{t("moe.apply", tuning.best)}</button>
    {/if}
  {/if}
</section>

<style>
  .scroll {
    overflow-x: auto;
  }

  .moe-tuning {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    margin: var(--space-2) 0;
  }

  h5 {
    margin: 0;
    font-size: var(--text-sm);
  }

  .line {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
  }

  table {
    border-collapse: collapse;
    font-size: var(--text-sm);
  }

  th,
  td {
    text-align: left;
    padding: var(--space-1) var(--space-2);
    border-bottom: 1px solid var(--color-border);
  }

  tr.best td {
    font-weight: 600;
  }

  .help,
  .muted {
    margin: 0;
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .problem {
    margin: 0;
    color: var(--color-danger);
  }
</style>
