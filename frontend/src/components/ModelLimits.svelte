<script lang="ts">
  // « Jusqu'où il suit » for one installed model (lutin.model_limits, 3.0 E.10): the lengths where it still finds three hidden codes, the first where
  // it loses one, and whether thinking gives it more right answers. The conversations are kept to that length unless the person ignores the measure;
  // thinking stays the person's choice: a button changes the default, nothing does it alone.
  import { onDestroy, untrack } from "svelte";
  import Icon from "./Icon.svelte";
  import { api, ApiError } from "../lib/api";
  import { held } from "../lib/held";
  import { language, t } from "../lib/messages";
  import { scale, short, type Limits, type Mark } from "../lib/model_limits";

  let { engine, model, canConfigure, waiting = false }: { engine: string; model: string; canConfigure: boolean; waiting?: boolean } = $props(); // `waiting`: the panel measures the speed

  const uid = $props.id();
  const seconds = new Intl.NumberFormat(language(), { maximumFractionDigits: 0 });
  const path = $derived(`/engines/${encodeURIComponent(engine)}/limits`);

  let limits = $state<Limits | null>(null);
  let problem = $state("");
  let busy = $state(false);
  let timer: ReturnType<typeof setTimeout> | undefined;
  let alive = true;

  const steps = $derived(limits && (limits.running || limits.measure) ? scale(limits) : []);
  const measure = $derived(limits?.running ? null : (limits?.measure ?? null));
  const thinking = $derived(measure?.thinking ?? null);
  const wanted = $derived(thinking?.advised === "on" ? true : thinking?.advised === "off" ? false : null);
  const WORDS: Record<Mark, string> = { held: t("limits.held"), lost: t("limits.lost"), next: t("limits.next"), untried: t("limits.untried") };

  const explain = (cause: unknown): string => (cause instanceof ApiError && cause.message ? cause.message : t("error.generic", String(cause)));

  function follow(): void {
    clearTimeout(timer);
    // `busy`: another measure runs, and this one can begin once it ends
    if (alive && (limits?.running || limits?.busy)) timer = setTimeout(() => void read(), 1500);
  }

  async function read(): Promise<void> {
    const asked = model;
    try {
      const found = await api<Limits>("GET", `${path}?model=${encodeURIComponent(asked)}`);
      if (!alive || asked !== model) return;
      if (!limits) problem = "";
      limits = found;
    } catch (cause) {
      if (!alive || asked !== model) return;
      if (!limits) problem = explain(cause); // nothing to show yet: the button would stay grey without a word
    }
    follow();
  }

  async function send(more: Record<string, boolean> = {}): Promise<void> {
    problem = "";
    busy = true;
    try {
      const found = await api<Limits>("POST", path, { model, ...more });
      if (alive) limits = found;
    } catch (cause) {
      if (alive) problem = explain(cause);
    }
    busy = false;
    follow();
  }

  async function setThinking(on: boolean): Promise<void> {
    problem = "";
    busy = true;
    try {
      await api("PATCH", "/settings", { thinking: on });
      if (alive && limits) limits.thinking_default = on;
    } catch (cause) {
      if (alive) problem = explain(cause);
    }
    busy = false;
  }

  $effect(() => {
    void [engine, model];
    untrack(() => void read());
  });
  onDestroy(() => {
    alive = false;
    clearTimeout(timer);
  });
</script>

<section class="model-limits" aria-labelledby={uid + "-title"} aria-busy={limits?.running}>
  <div class="head">
    <div>
      <h4 id={uid + "-title"}>{t("limits.title")}</h4>
      <p class="muted">{t("limits.help")}</p>
    </div>
    {#if limits?.running}
      <button type="button" class="button" disabled={busy || !canConfigure} onclick={() => send({ stop: true })}>{t("search.stop")}</button>
    {:else}
      <button type="button" class="button" disabled={busy || waiting || !limits || limits.busy || !canConfigure} onclick={() => send()}><Icon name="search" size={16} />{" "}{t(measure ? "placement.measure_again" : "limits.start")}</button>
    {/if}
  </div>

  {#if limits?.running}<p class="muted" role="status"><span class="dots" aria-hidden="true"><i></i><i></i><i></i></span> {t(limits.step === "thinking" ? "limits.running_thinking" : "limits.running")}</p>{/if}

  {#if steps.length}
    <ol class="scale" class:ignored={measure?.ignored} aria-label={t("limits.scale")}>
      {#each steps as step (step.tokens)}
        <li class={step.mark}><span class="rail" aria-hidden="true"><i>{#if step.mark === "held"}<Icon name="check" size={14} />{:else if step.mark === "lost"}<Icon name="close" size={14} />{/if}</i></span><b>{short(step.tokens)}</b><small>{WORDS[step.mark]}</small></li>
      {/each}
    </ol>
  {/if}

  {#if measure}
    <ul class="advice">{#each measure.advice as line (line)}<li>{line}</li>{/each}</ul>
    {#if thinking}
      <p class="muted">{t("limits.thinking_figures", thinking.without.right, seconds.format(thinking.without.seconds), thinking.with.right, seconds.format(thinking.with.seconds))}</p>
    {/if}
    {#if canConfigure}
      <div class="actions">
        {#if measure.window}<label><input type="checkbox" checked={!measure.ignored} use:held={{ value: !measure.ignored, busy }} disabled={busy} onchange={(event) => send({ ignore: !event.currentTarget.checked })} /> {t("limits.follow")}</label>{/if}
        {#if wanted !== null && limits && limits.thinking_default !== wanted}<button type="button" class="button" disabled={busy} onclick={() => setThinking(wanted)}>{t(wanted ? "limits.thinking_on" : "limits.thinking_off")}</button>{/if}
      </div>
    {/if}
  {/if}
  {#if limits?.error}<p class="problem" role="alert">{limits.error}</p>{/if}
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
</section>

<style>
  .model-limits {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
    padding-top: var(--space-4);
    border-top: 1px solid var(--color-border);
  }

  .head,
  .actions {
    display: flex;
    flex-wrap: wrap;
    align-items: flex-start;
    justify-content: space-between;
    gap: var(--space-2) var(--space-4);
  }

  .head > div {
    flex: 1 1 16rem;
  }

  .actions {
    align-items: center;
  }

  .actions label {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    min-height: var(--target);
    font-size: var(--text-sm);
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

  .scale {
    display: grid;
    grid-auto-columns: minmax(0, 1fr);
    grid-auto-flow: column;
    margin: 0;
    padding: 0;
    list-style: none;
    transition: opacity var(--motion-base);
  }

  .scale.ignored {
    opacity: 0.6;
  }

  .scale li {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 2px;
    min-width: 0;
    text-align: center;
    font-size: var(--text-sm);
  }

  .scale small {
    color: var(--color-text-muted);
    font-size: var(--text-xs);
  }

  .rail {
    position: relative;
    display: grid;
    place-items: center;
    width: 100%;
    height: 1.75rem;
  }

  .rail::before {
    content: "";
    position: absolute;
    inset: 50% 0 auto;
    height: 0.25rem;
    transform: translateY(-50%);
    background: var(--color-surface-raised);
  }

  .scale li:first-child .rail::before {
    border-radius: var(--radius-pill) 0 0 var(--radius-pill);
  }

  .scale li:last-child .rail::before {
    border-radius: 0 var(--radius-pill) var(--radius-pill) 0;
  }

  .rail i {
    position: relative;
    display: grid;
    place-items: center;
    width: 1.5rem;
    height: 1.5rem;
    border: 2px solid var(--color-border-strong);
    border-radius: var(--radius-pill);
    background: var(--color-surface);
  }

  .held .rail::before {
    background: var(--color-accent);
  }

  .held .rail i {
    border-color: var(--color-accent);
    background: var(--color-accent);
    color: var(--color-on-accent);
  }

  .lost .rail i {
    border-color: var(--color-danger);
    color: var(--color-danger);
  }

  .next .rail i {
    border-color: var(--color-accent);
    background: var(--color-accent-soft);
  }

  .advice {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    margin: 0;
    padding: 0;
    list-style: none;
    font-weight: var(--weight-strong);
  }

  .problem {
    color: var(--color-danger);
  }
</style>
