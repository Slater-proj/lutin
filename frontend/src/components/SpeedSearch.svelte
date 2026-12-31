<script lang="ts">
  // « Optimiser (5 min) » for one installed model of llama.cpp (lutin.llamacpp_sweep, 3.0 E.4): Lutin starts its server with one change at a time,
  // times each, and proposes what pays. Nothing changes before « Appliquer »; what is applied belongs to this model and can be given back.
  import { onDestroy, onMount } from "svelte";
  import Icon from "./Icon.svelte";
  import { api, ApiError } from "../lib/api";
  import { language, t } from "../lib/messages";
  import { bars, optionsName, progress, type Figures, type Search } from "../lib/speed_search";

  let { model, canConfigure, waiting = false, onchanged }: { model: string; canConfigure: boolean; waiting?: boolean; onchanged?: () => void } = $props();

  const PATH = "/engines/llamacpp/sweep";
  const uid = $props.id();
  const whole = new Intl.NumberFormat(language(), { maximumFractionDigits: 0 });
  const one = new Intl.NumberFormat(language(), { maximumFractionDigits: 1 });

  let search = $state<Search | null>(null);
  let problem = $state("");
  let busy = $state(false);
  let timer: ReturnType<typeof setTimeout> | undefined;
  let alive = true;

  const running = $derived(search?.state === "running");
  const mine = $derived(search?.model === model && search.state !== "idle");
  const drawn = $derived(mine && search ? bars(search.trials) : []);
  const winner = $derived(search ? search.trials.reduce((last, trial, index) => (trial.kept && index > 0 ? index : last), -1) : -1);
  const inUse = $derived(search?.kept[model] ?? null);

  const applied = $derived(!!inUse && !!search?.best && optionsName(inUse) === optionsName(search.best));

  function follow(): void {
    clearTimeout(timer);
    if (alive && running) timer = setTimeout(() => void read(), 1500);
  }

  async function read(): Promise<void> {
    const found = await api<Search>("GET", PATH).catch(() => search);
    if (!alive) return;
    search = found;
    follow();
  }

  async function send(body: Record<string, unknown>, changed = false): Promise<void> {
    problem = "";
    busy = true;
    try {
      const found = await api<Search>("POST", PATH, body);
      if (alive) search = found;
      if (changed) onchanged?.();
    } catch (cause) {
      if (alive) problem = cause instanceof ApiError && cause.message ? cause.message : t("error.generic", String(cause));
    }
    busy = false;
    follow();
  }

  onMount(() => void read());
  onDestroy(() => {
    alive = false;
    clearTimeout(timer);
  });

  const figure = (value: number | null): string => (value === null ? "–" : (value < 100 ? one : whole).format(value));
  const gain = (before: Figures, after: Figures): string =>
    [
      before.reading && after.reading && before.reading !== after.reading ? t("search.gain_reading", figure(before.reading), figure(after.reading)) : "",
      before.writing && after.writing && before.writing !== after.writing ? t("search.gain_writing", figure(before.writing), figure(after.writing)) : "",
    ]
      .filter(Boolean)
      .join(" · ");
</script>

<section class="speed-search" aria-labelledby={uid + "-title"} aria-busy={running && mine}>
  <div class="head">
    <div>
      <h4 id={uid + "-title"}>{t("search.title")}</h4>
      <p class="muted">{t("search.help")}</p>
    </div>
    {#if running && mine}
      <button type="button" class="button" disabled={busy || !canConfigure} onclick={() => send({ stop: true })}>{t("search.stop")}</button>
    {:else}
      <button type="button" class="button" disabled={busy || running || waiting || !canConfigure} onclick={() => send({ model })}><Icon name="spark" size={16} />{" "}{t(mine ? "search.again" : "search.start")}</button>
    {/if}
  </div>

  {#if running && !mine}<p class="muted" role="status">{t("search.elsewhere", search?.model ?? "")}</p>{/if}

  {#if mine && search}
    {#if running}
      <div class="time" role="progressbar" aria-label={t("search.title")} aria-valuemin="0" aria-valuemax="100" aria-valuenow={Math.round(progress(search) * 100)}><span style:transform={`scaleX(${progress(search)})`}></span></div>
      <p class="muted" role="status">{t("search.running")}</p>
    {:else}
      <p class="advice" role="status">{search.advice}</p>
    {/if}
    {#if search.trials.length}
      <ul class="trials">
        {#each search.trials as trial, index (index)}
          <li class:kept={index === winner} class:failed={!!trial.error}>
            <span class="name">{optionsName(trial)}{#if index === winner}<span class="badge">{t("search.better")}</span>{/if}</span>
            {#if trial.error}
              <span class="muted wide" title={trial.error}>{t("search.failed")}</span>
            {:else}
              <span class="bar"><small>{t("search.reading")}</small><span class="track" aria-hidden="true"><i style:transform={`scaleX(${drawn[index]?.reading ?? 0})`}></i></span><b>{figure(trial.reading)}</b></span>
              <span class="bar"><small>{t("search.writing")}</small><span class="track" aria-hidden="true"><i style:transform={`scaleX(${drawn[index]?.writing ?? 0})`}></i></span><b>{figure(trial.writing)}</b></span>
            {/if}
          </li>
        {/each}
      </ul>
      <p class="muted unit">{t("search.unit")}</p>
    {/if}
    {#if search.best && !running && canConfigure && !applied}
      <div><button type="button" class="button primary" disabled={busy} onclick={() => send({ apply: true }, true)}>{t("search.apply", optionsName(search.best))}</button></div>
    {/if}
  {/if}

  {#if inUse}
    <div class="in-use">
      <Icon name={inUse.in_use ? "check" : "info"} size={18} />
      <p><b>{t(!inUse.in_use ? "search.not_in_use" : inUse.after.writing ? "search.in_use" : "search.chosen", optionsName(inUse))}</b>{" "}<span class="muted">{gain(inUse.before, inUse.after)}</span></p>
      {#if canConfigure}<button type="button" class="button quiet" disabled={busy || running} onclick={() => send({ forget: model }, true)}>{t("search.forget")}</button>{/if}
    </div>
  {/if}
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
</section>

<style>
  .speed-search {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
    padding-top: var(--space-4);
    border-top: 1px solid var(--color-border);
  }

  .head {
    display: flex;
    flex-wrap: wrap;
    align-items: flex-start;
    justify-content: space-between;
    gap: var(--space-2) var(--space-4);
  }

  .head > div {
    flex: 1 1 16rem;
  }

  h4,
  p {
    margin: 0;
  }

  h4 {
    font-size: var(--text-md);
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .time {
    height: 0.4rem;
    overflow: hidden;
    border-radius: var(--radius-pill);
    background: var(--color-surface-raised);
  }

  .time span {
    display: block;
    height: 100%;
    border-radius: inherit;
    background: var(--color-accent);
    transform-origin: left;
    transition: transform var(--motion-slow, 400ms) linear;
  }

  .advice {
    font-weight: var(--weight-strong);
  }

  .trials {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .trials li {
    display: grid;
    grid-template-columns: minmax(9rem, 1.1fr) repeat(2, minmax(0, 1fr));
    align-items: center;
    gap: var(--space-1) var(--space-4);
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
    background: var(--color-bg);
    font-size: var(--text-sm);
  }

  .trials li.kept {
    border-color: var(--color-accent);
    background: var(--color-accent-soft);
  }

  .trials .wide {
    grid-column: 2 / -1;
  }

  .name {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-1) var(--space-2);
  }

  .badge {
    padding: 0 var(--space-2);
    border-radius: var(--radius-pill);
    background: var(--color-accent);
    color: var(--color-on-accent);
    font-size: var(--text-2xs);
    font-weight: var(--weight-strong);
  }

  .bar {
    display: grid;
    grid-template-columns: 4rem minmax(0, 1fr) 3.5rem;
    align-items: center;
    gap: var(--space-2);
  }

  .bar small {
    color: var(--color-text-muted);
  }

  .bar b {
    text-align: end;
    font-variant-numeric: tabular-nums;
  }

  .track {
    height: 0.4rem;
    overflow: hidden;
    border-radius: var(--radius-pill);
    background: var(--color-surface-raised);
  }

  .track i {
    display: block;
    height: 100%;
    border-radius: inherit;
    background: var(--color-accent);
    transform-origin: left;
    transition: transform var(--motion-base);
  }

  .unit {
    font-size: var(--text-xs);
  }

  .in-use {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
    padding: var(--space-2) var(--space-3);
    border-radius: var(--radius-md);
    background: var(--color-accent-soft);
    font-size: var(--text-sm);
  }

  .in-use p {
    flex: 1 1 14rem;
  }

  .problem {
    color: var(--color-danger);
  }

  @container placement (max-width: 34rem) {
    .trials li {
      grid-template-columns: minmax(0, 1fr);
    }

    .trials .wide {
      grid-column: 1;
    }
  }
</style>
