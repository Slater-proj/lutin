<script lang="ts">
  // The engines for very large models (ADR 0060): Strata, Basalt and Basalt-Ada. The person installs them; Lutin says what this machine's card allows, starts and
  // stops Basalt, converts a GGUF into a separate file once its size was shown, and answers through the server found at the usual address.
  import { seenInterval } from "../lib/seen_interval";
  import { onMount } from "svelte";
  import { api } from "../lib/api";
  import { explainError } from "../lib/session_rights";
  import { formatBytes } from "../lib/format";
  import { language, t } from "../lib/messages";
  import { answers, busy as working, offered, share, type ConversionPlan, type OptionalEngine, type OptionalEngines } from "../lib/optional_engines";
  import Icon from "./Icon.svelte";

  let { canConfigure, onuse }: { canConfigure: boolean; onuse: () => void } = $props();

  const lang = language();
  let seen = $state<OptionalEngines | null>(null);
  let folders = $state<Record<string, string>>({});
  let gguf = $state("");
  let plan = $state<ConversionPlan | null>(null);
  let sending = $state(""); // the engine an action runs for
  let problem = $state("");

  const path = (engine: OptionalEngine, action: string): string => `/optional-engines/${encodeURIComponent(engine.id)}${action}`;
  const others = $derived(seen ? seen.engines.filter((engine) => !engine.possible) : []);

  async function load(): Promise<void> {
    seen = await api<OptionalEngines>("GET", "/optional-engines");
  }

  async function act(engine: OptionalEngine, action: () => Promise<OptionalEngines | void>): Promise<void> {
    if (sending) return;
    sending = engine.id;
    problem = "";
    try {
      seen = (await action()) ?? seen;
    } catch (cause) {
      problem = explainError(cause);
    }
    sending = "";
  }

  const place = (engine: OptionalEngine): Promise<void> => act(engine, () => api("PATCH", path(engine, ""), { folder: folders[engine.id] ?? "" }));
  const start = (engine: OptionalEngine, pack: string): Promise<void> => act(engine, () => api("POST", path(engine, "/start"), { pack }));
  const stop = (engine: OptionalEngine): Promise<void> => act(engine, () => api("POST", path(engine, "/stop"), {}));
  const measure = (engine: OptionalEngine): Promise<void> => act(engine, async () => void (plan = await api<ConversionPlan>("POST", path(engine, "/conversion/plan"), { gguf })));
  const cancel = (engine: OptionalEngine): Promise<void> => act(engine, () => api("DELETE", path(engine, "/conversion"), {}));
  const convert = (engine: OptionalEngine): Promise<void> =>
    act(engine, async () => {
      const answer = await api<OptionalEngines>("POST", path(engine, "/conversion"), { gguf });
      plan = null;
      return answer;
    });

  /** Answer with the server found: the OpenAI-compatible engine takes its address and becomes the engine in use. */
  const use = (engine: OptionalEngine): Promise<void> =>
    act(engine, async () => {
      await api("PATCH", "/engines/openai/settings", { url: seen!.address });
      await api("PATCH", "/settings", { engine: "openai" });
      onuse();
    });

  onMount(() => {
    void load().catch((cause) => (problem = explainError(cause)));
    const timer = seenInterval(() => {
      if (!sending && seen && (working(seen) || !seen.detected)) void load().catch(() => undefined);
    }, 1500);
    return () => clearInterval(timer);
  });
</script>

{#snippet card(engine: OptionalEngine)}
  {@const live = seen !== null && answers(seen, engine)}
  <li data-optional={engine.id}>
    <p class="line">
      <strong>{engine.name}</strong>
      {#if live}<span class="state on">{seen!.server!.loaded ? t("optional.answers") : seen!.server!.percent !== null ? t("optional.loading", String(Math.round(seen!.server!.percent))) : t("optional.loading_unknown")}</span>{/if}
      <span class="chip">{t("optional.one_person")}</span>
      {#if engine.own_format}<span class="chip">{t("optional.own_format")}</span>{/if}
    </p>
    <p>{t(engine.id === "strata" ? "optional.strata" : engine.id === "basalt" ? "optional.basalt" : "optional.ada")}</p>
    {#if engine.reason}<p class="muted"><Icon name="info" size={16} />{" "}{engine.reason}</p>{/if}

    {#if live && !seen!.server!.loaded && seen!.server!.percent !== null}<progress max="100" value={seen!.server!.percent} aria-label={engine.name}></progress>{/if}
    {#if live}
      <p class="actions">
        {#if seen!.server!.loaded}<button type="button" class="button primary" disabled={!canConfigure || sending !== ""} onclick={() => use(engine)}>{t("optional.use")}</button>{/if}
        {#if engine.started}<button type="button" class="button" disabled={!canConfigure || sending !== ""} onclick={() => stop(engine)}>{t("engines.action.stop")}</button>{/if}
      </p>
    {:else if !engine.own_format}
      <p class="actions"><a class="button quiet" href={engine.site} target="_blank" rel="noopener noreferrer">{t("optional.get")}<span class="visually-hidden"> {engine.name}</span></a></p>
      <p class="muted">{t("optional.strata_start", seen!.address)}</p>
    {:else if !engine.folder}
      <p class="actions"><a class="button quiet" href={engine.site} target="_blank" rel="noopener noreferrer">{t("optional.get")}<span class="visually-hidden"> {engine.name}</span></a></p>
      <form onsubmit={(event) => { event.preventDefault(); void place(engine); }}>
        <label>{t("optional.folder")}<input type="text" bind:value={folders[engine.id]} placeholder={t("optional.folder_example")} disabled={!canConfigure} /></label>
        <button type="submit" class="button" disabled={!canConfigure || sending !== "" || !folders[engine.id]}>{t("web.save")}</button>
      </form>
    {/if}

    {#if engine.folder}
      {#if !live}
        {#if engine.packs.length}
          <ul class="packs">
            {#each engine.packs as pack (pack.name)}
              <li><span class="name">{pack.name}</span><span class="muted">{formatBytes(pack.bytes, lang)}</span><button type="button" class="button" disabled={!canConfigure || sending !== "" || seen!.server !== null} onclick={() => start(engine, pack.name)}>{t("engines.action.start")}<span class="visually-hidden"> {pack.name}</span></button></li>
            {/each}
          </ul>
          {#if seen!.server !== null}<p class="muted">{t("optional.port_taken", seen!.address)}</p>{/if}
        {:else}<p class="muted">{t("optional.no_pack")}</p>{/if}
      {/if}
      {#if engine.ended && !live && sending !== engine.id}<p class="problem ended" role="alert">{engine.ended}</p>{/if}
      {#if sending === engine.id && !live}<p class="muted" role="status">{t("optional.starting")}</p>{/if}

      {#if seen!.task.engine === engine.id && seen!.task.running}
        {@const done = share(seen!.task)}
        <progress max="100" value={done ?? undefined} aria-label={t("optional.convert")}></progress>
        <p class="muted" role="status">{t("optional.converting")}{done !== null ? " · " + t("percent", done) : ""}{seen!.task.text ? " · " + seen!.task.text : ""}</p>
        <p class="actions"><button type="button" class="button" disabled={!canConfigure} onclick={() => cancel(engine)}>{t("engines.cancel_task")}</button></p>
      {:else if engine.converts}
        {#if seen!.task.engine === engine.id && seen!.task.error}<p class="problem" role="alert">{seen!.task.error}</p>
        {:else if seen!.task.engine === engine.id && seen!.task.text}<p class="muted" role="status">{seen!.task.text}</p>{/if}
        <details>
          <summary>{t("optional.convert")}</summary>
          <p class="muted">{t("optional.convert_help")}</p>
          <form onsubmit={(event) => { event.preventDefault(); void measure(engine); }}>
            <label>{t("optional.gguf")}<input type="text" bind:value={gguf} oninput={() => (plan = null)} disabled={!canConfigure} /></label>
            <button type="submit" class="button" disabled={!canConfigure || sending !== "" || !gguf}>{t("optional.see_room")}</button>
          </form>
          {#if plan}
            <p role="status">{t("optional.plan", formatBytes(plan.bytes, lang), plan.target, formatBytes(plan.free, lang))}</p>
            {#if plan.exists}<p class="problem">{t("optional.exists")}</p>
            {:else if !plan.fits}<p class="problem">{t("optional.no_room")}</p>
            {:else}<p class="actions"><button type="button" class="button primary" disabled={!canConfigure || sending !== ""} onclick={() => convert(engine)}>{t("optional.convert_now")}</button></p>{/if}
          {/if}
        </details>
      {/if}
      <details>
        <summary>{t("optional.where")}</summary>
        <p class="muted">{engine.folder}</p>
        <p class="actions"><button type="button" class="button quiet" disabled={!canConfigure || sending !== "" || engine.started} onclick={() => act(engine, () => api("PATCH", path(engine, ""), { folder: "" }))}>{t("optional.forget")}</button></p>
      </details>
    {/if}
  </li>
{/snippet}

{#if seen && seen.detected}
  <details class="optional" open={seen.server !== null || seen.engines.some((engine) => engine.folder !== "")}>
    <summary>{t("optional.title")}</summary>
    <p class="muted">{t("optional.intro")}</p>
    {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
    <ul>{#each offered(seen) as engine (engine.id)}{@render card(engine)}{/each}</ul>
    {#if others.length}
      <ul class="cannot">
        {#each others as engine (engine.id)}<li data-optional={engine.id}><strong>{engine.name}</strong><span class="muted">{engine.reason}</span></li>{/each}
      </ul>
    {/if}
  </details>
{/if}

<style>
  .optional {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
  }

  summary {
    display: inline-flex;
    align-items: center;
    min-height: var(--target);
    color: var(--color-accent-text);
    cursor: pointer;
  }

  p {
    margin: 0 0 var(--space-2);
  }

  ul {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
    margin: 0 0 var(--space-3);
    padding: 0;
    list-style: none;
  }

  .optional > ul:not(.cannot) > li {
    padding: var(--space-4);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
  }

  .cannot {
    gap: var(--space-1);
  }

  .cannot li {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-1) var(--space-3);
  }

  .line,
  .actions {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
  }

  .packs {
    gap: var(--space-1);
  }

  .packs li {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto auto;
    align-items: center;
    gap: var(--space-3);
  }

  .name {
    overflow-wrap: anywhere;
  }

  form {
    display: flex;
    flex-wrap: wrap;
    align-items: flex-end;
    gap: var(--space-2);
    margin-bottom: var(--space-2);
  }

  label {
    flex: 1 1 18rem;
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    font-size: var(--text-sm);
    font-weight: 600;
  }

  input {
    font-weight: 400;
  }

  progress {
    width: 100%;
    accent-color: var(--color-accent);
  }

  .state,
  .chip {
    padding: 0 var(--space-2);
    border-radius: var(--radius-pill);
    font-size: var(--text-xs);
    font-weight: 600;
  }

  .state.on {
    background: var(--color-accent-soft);
    color: var(--color-accent-text);
  }

  .chip {
    background: var(--color-surface-raised);
    color: var(--color-text-muted);
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
    overflow-wrap: anywhere;
  }

  .problem {
    color: var(--color-danger);
    font-size: var(--text-sm);
  }
</style>
