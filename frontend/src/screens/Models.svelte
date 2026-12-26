<script lang="ts">
  // The Models screen: the models of the engine in use in three parts, the same for every engine (ADR 0020: Recommended, Search, Installed, drawn by
  // EngineModels), the downloads that stopped or failed, the measures, the engines and the other machines. One presentation whatever the engine
  // (maintainer, 2026-11-22: « je veux quelque chose d'unifié en front, pareil peu importe le moteur et la source »): the guide by roles and the catalogue by
  // family that only Ollama and llama.cpp had here are gone from this screen (the guide stays in the first launch); a model by its name is in Search.
  import { onMount, untrack } from "svelte";
  import Sections from "../components/Sections.svelte";
  import Engines from "../components/Engines.svelte";
  import EngineModels from "../components/EngineModels.svelte";
  import ModelProposals from "../components/ModelProposals.svelte";
  import OnlineModels from "../components/OnlineModels.svelte";
  import Measures from "../components/Measures.svelte";
  import { api, ApiError } from "../lib/api";
  import { may } from "../lib/rights.svelte";
  import { pageOf } from "../lib/address";
  import { MODELS_GROUPS, flatten, type ModelsTab } from "../lib/menu_groups";
  import { t, type MessageKey } from "../lib/messages";
  import { activity } from "../lib/activity_watch.svelte";
  import type { Download, Models, Status } from "../lib/types";

  let { status, onchanged }: { status: Status | null; onchanged: () => void } = $props();
  // Ollama and llama.cpp share the catalogue of Lutin (Ollama tags, which llama.cpp downloads without Ollama) and its proposals of the daily check.
  const CATALOGUE: readonly string[] = ["ollama", "llamacpp"];

  let models = $state<Models | null>(null);
  let problem = $state("");
  let refresh = $state(0); // bumped when a download starts: the engine cards are read again and show its progress
  // The parts of the screen, laid out like Settings and Agents (a list on the left, each part an address `#/models/<part>`; maintainer, 2026-11-22:
  // one presentation everywhere). With no part in the address, a wide screen opens the installed models, or the recommended ones when none is installed.
  const TABS: readonly ModelsTab[] = flatten(MODELS_GROUPS);
  type Tab = ModelsTab;
  const LABELS: Record<Tab, MessageKey> = {
    installed: "models.tab_installed", recommended: "models.tab_recommended", search: "models.tab_search",
    measures: "models.tab_measures", engines: "models.tab_engines", online: "models.tab_online",
  };
  let chosen = $state<Tab | null>(pageOf(location.hash, TABS));
  const tab = $derived<Tab>(chosen ?? (models && models.models.length === 0 ? "recommended" : "installed"));

  const engine = $derived(status?.engine.id ?? "");
  const engineName = $derived(status?.engine.name ?? engine);
  const catalogue = $derived(CATALOGUE.includes(engine));
  const canConfigure = $derived(may());
  // the installed part is read again when the list of the engine changes (a download ended, a model was deleted elsewhere)
  const installedKey = $derived(models ? models.current + "|" + models.models.map((model) => model.name).join(",") + "|" + models.downloads.map((download) => download.name + download.state).join(",") : "");
  const ended = $derived(models?.downloads.filter((download) => download.state === "failed" || download.state === "stopped") ?? []);
  let stopping = $state("");
  const changed = (): void => {
    void guarded(load);
    onchanged();
  };

  function explain(cause: unknown): string {
    if (cause instanceof ApiError) return cause.message || (cause.code === "unreachable" ? t("error.unreachable") : t("error.generic", cause.code));
    return t("error.generic", String(cause));
  }

  async function guarded(action: () => Promise<void>): Promise<void> {
    try {
      problem = "";
      await action();
    } catch (cause) {
      problem = explain(cause);
    }
  }

  async function load(): Promise<void> {
    models = await api<Models>("GET", "/models");
    // nothing installed and no part named: the recommended ones are the first useful part (the list of a wide screen marks it too)
    if (chosen === null && models.models.length === 0 && !matchMedia("(max-width: 720px)").matches) {
      history.replaceState(null, "", "#/models/recommended");
      chosen = "recommended";
    }
  }

  // one that ended leaves the list
  const forget = (download: Download): Promise<void> =>
    guarded(async () => {
      stopping = download.name;
      try {
        await api("DELETE", "/models/downloads/" + encodeURIComponent(download.name));
        await load();
      } finally {
        stopping = "";
      }
    });

  // The engine goes on from what it already has; the room on the disk is checked again first.
  const again = (download: Download): Promise<void> =>
    guarded(async () => {
      stopping = download.name;
      try {
        await api("POST", "/models", { name: download.name });
        await load();
      } finally {
        stopping = "";
      }
    });

  // A download that ends (lib/activity_watch.svelte.ts follows them all) changes the list. Read once more a second later: the server lists the models, then
  // the downloads, so a read that falls on the very end can show the download done and the model still missing.
  let endedSeen = activity.ended;
  $effect(() => {
    if (activity.ended === endedSeen) return;
    endedSeen = activity.ended;
    untrack(() => void load().catch(() => undefined));
    setTimeout(() => void load().catch(() => undefined), 1000);
  });

  onMount(() => {
    void guarded(load);
    const onHash = (): void => void (chosen = pageOf(location.hash, TABS));
    addEventListener("hashchange", onHash);
    return () => removeEventListener("hashchange", onHash);
  });
</script>

<section class="models">
  <header>
    <h1>{t("models.title")}</h1>
    {#if models}
      <p class="engine" class:down={!models.running}>
        <span class="dot" aria-hidden="true"></span>
        {models.running ? t("models.engine_running", status?.engine.name ?? models.engine) : t("models.engine_stopped", status?.engine.name ?? models.engine)}
      </p>
    {/if}
  </header>

  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  {#if models && !models.running}<p class="hint">{t("models.engine_hint")} <a href="#/models/engines">{t("models.tab_engines")}</a></p>{/if}

  {#if ended.length}
    <!-- what comes down is in the banner of every screen and on the card of the model; only what stopped or failed waits here for the person -->
    <h2>{t("models.downloads")}</h2>
    <ul class="cards downloads">
      {#each ended as download (download.name)}
        <li class="card" data-state={download.state}>
          <div class="line">
            <strong>{download.name}</strong>
            <span class="tag" class:bad={download.state === "failed"}>{t(("models.state_" + download.state) as "models.state_done")}</span>
          </div>
          {#if download.text}<p class={download.state === "failed" ? "error" : "muted"}>{download.text}</p>{/if}
          {#if download.restart_engine_advised}<p class="muted">{t("models.restart_advised")}</p>{/if}
          {#if download.update_engine_advised}<p><a class="button" href="#/models/engines">{t("failure.update_engine")}</a></p>{/if}
          {#if canConfigure}
            <div class="actions">
              <button type="button" class="button" disabled={stopping === download.name} onclick={() => again(download)}>{t("models.download_again")}</button>
              <button type="button" class="button quiet" disabled={stopping === download.name} onclick={() => forget(download)}>{t("models.download_forget")}</button>
            </div>
          {/if}
        </li>
      {/each}
    </ul>
  {/if}

  <Sections ids={TABS} groups={MODELS_GROUPS} groupLabel={(id) => t(("models.group." + id) as MessageKey)} label={(id) => t(LABELS[id as Tab])} base="#/models" navLabel={t("models.tabs")} backLabel={t("models.back")} {chosen}>
  {#if tab === "engines"}
    {#key refresh}
      <Engines {canConfigure} onchanged={changed} />
    {/key}
  {:else if tab === "online"}
    <OnlineModels offline={!!status?.offline} />
  {:else if !engine}
    <!-- the state of the server says which engine is in use; the models of an engine without a name are asked nowhere -->
    <p class="muted" role="status">{t("engines.loading")}</p>
  {:else if tab === "recommended"}
    <EngineModels {engine} {engineName} part="recommended" {canConfigure} onchanged={changed} onstarted={() => void guarded(load)} />
  {:else if tab === "search"}
    <EngineModels {engine} {engineName} part="search" {canConfigure} onchanged={changed} onstarted={() => { refresh += 1; void guarded(load); }} />
  {:else if tab === "measures"}
    <Measures {engine} {engineName} installed={models?.models.map((model) => model.name) ?? []} {canConfigure} />
  {:else if tab === "installed"}
    <EngineModels {engine} {engineName} part="installed" {canConfigure} {installedKey} onchanged={changed} onstarted={() => void guarded(load)} />
    {#if catalogue}
      <ModelProposals onchanged={changed} /><!-- after the list: the models first, keeping them up to date second -->
    {/if}
  {/if}
  </Sections>
</section>

<style>
  .downloads .actions {
    display: flex;
    gap: var(--space-2);
  }

  .models {
    display: flex;
    flex-direction: column;
    gap: var(--space-4);
    width: 100%;
    max-width: var(--page-max);
    margin: 0 auto;
    padding: var(--space-5) var(--space-4);
    position: relative; /* the texts hidden for the eyes inside are placed here and scroll with it, never by <main> (which would scroll too) */
    overflow-y: auto;
  }

  header {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: var(--space-3);
  }

  h1 {
    font-size: var(--text-xl);
    letter-spacing: -0.02em;
  }

  h2 {
    font-size: var(--text-lg);
  }

  .engine {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
    padding: 0.25rem var(--space-3);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-pill);
    font-size: var(--text-sm);
  }

  .dot {
    width: 0.6rem;
    height: 0.6rem;
    border-radius: var(--radius-pill);
    background: var(--color-accent);
  }

  .engine.down .dot {
    background: var(--color-danger);
  }

  .problem {
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-danger);
    border-radius: var(--radius-md);
    background: var(--color-danger-soft);
  }

  .hint {
    padding: var(--space-2) var(--space-3);
    border-radius: var(--radius-md);
    background: var(--color-warning-soft);
    font-size: var(--text-sm);
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .cards {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(min(100%, 28rem), 1fr));
    align-items: start;
    gap: var(--space-2);
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .card {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: var(--space-2) var(--space-4);
    padding: var(--space-3) var(--space-4);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
  }

  .downloads .card {
    flex-direction: column;
    align-items: stretch;
  }

  .line {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2) var(--space-3);
    min-width: 0;
    overflow-wrap: anywhere;
  }

  .tag {
    padding: 0.1rem var(--space-3);
    border-radius: var(--radius-pill);
    background: var(--color-accent-soft);
    color: var(--color-accent-text);
    font-size: var(--text-xs);
    font-weight: 650;
  }

  .tag.bad {
    background: var(--color-danger-soft);
    color: var(--color-danger);
  }

  .error {
    color: var(--color-danger);
    font-size: var(--text-sm);
  }

</style>
