<script lang="ts">
  // « Prepare Lutin for me »: what will be done on this machine, with its size, one yes, then the same list tells how far it is. The work is the server's
  // (lutin.prepare): closing the page stops nothing, and coming back finds the list where it is.
  import { onMount } from "svelte";
  import DownloadRing from "./DownloadRing.svelte";
  import Icon, { type IconName } from "./Icon.svelte";
  import { api, ApiError } from "../lib/api";
  import { formatBytes } from "../lib/format";
  import { language, t, type MessageKey } from "../lib/messages";
  import { downloadSize, rows, WANTED, type Preparation, type Wanted } from "../lib/prepare";
  import { seenInterval } from "../lib/seen_interval";

  let { onready, onmanual }: { onready: () => void; onmanual: () => void } = $props();

  const lang = language();
  const gb = (value: number): string => formatBytes(Math.round(value * 1e9), lang);
  const ICONS: Record<string, IconName> = { engine: "system", fast: "spark", model: "models", settings: "focus" };

  let seen = $state<Preparation | null>(null);
  let wanted = $state<Wanted>("best");
  let busy = $state(false);
  let problem = $state("");
  let alive = true;

  const plan = $derived(seen?.plan ?? null);
  const going = $derived(seen?.state === "running");
  const list = $derived(seen ? rows(seen, wanted) : []);
  const size = $derived(plan ? downloadSize(plan, wanted) : 0);
  const blocker = $derived(plan ? (plan.blocker ?? (plan.free_gb !== null && size > plan.free_gb ? "no_space" : null)) : null);
  const failed = $derived(seen?.state === "failed" ? seen.steps.find((step) => step.state === "failed") : undefined);

  function explain(cause: unknown): string {
    if (cause instanceof ApiError) return cause.message || (cause.code === "unreachable" ? t("error.unreachable") : t("error.generic", cause.code));
    return t("error.generic", String(cause));
  }

  async function read(): Promise<void> {
    const answer = await api<Preparation>("GET", "/setup/prepare");
    if (!alive) return;
    seen = answer;
    if (answer.state === "done") onready();
  }

  async function act(method: "POST" | "DELETE"): Promise<void> {
    if (busy) return;
    busy = true;
    problem = "";
    try {
      await api(method, "/setup/prepare", method === "POST" ? { confirm: true, models: plan?.fast ? wanted : "best" } : undefined);
      await read();
    } catch (cause) {
      problem = explain(cause);
    }
    busy = false;
  }

  onMount(() => {
    void read().catch((cause: unknown) => (problem = explain(cause)));
    const timer = seenInterval(() => {
      if (going || !seen?.detected) void read().catch(() => undefined);
    }, 700);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  });
</script>

<section class="prepare" aria-labelledby="prepare-title">
  <h1 id="prepare-title" tabindex="-1">{t(going ? "prepare.title_going" : "prepare.title")}</h1>
  <p class="lead">{t(going ? "prepare.lead_going" : "prepare.lead")}</p>
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}

  {#if !seen || (!seen.detected && !going)}
    <p class="muted" role="status">{t("prepare.looking")}</p>
  {:else}
    <ol class="list" class:going>
      {#each list as row, index (row.id)}
        <li class={row.state} data-step={row.id} style={`--at: ${index}`}>
          <span class="mark" aria-hidden="true"><Icon name={row.state === "done" ? "check" : ICONS[row.id]} size={20} /></span>
          <div class="what">
            <strong>{t(("prepare.step." + row.id) as MessageKey)}{#if row.name}{" · "}{row.name}{/if}</strong>
            <span class="muted">
              {#if row.state === "failed"}{row.text}
              {:else if row.state === "running" && row.text}{row.text}
              {:else}{t(row.said as MessageKey)}{/if}
            </span>
          </div>
          <span class="end">
            {#if row.state === "running" && row.total}<DownloadRing done={row.done} total={row.total} label={row.name || t(("prepare.step." + row.id) as MessageKey)} />
            {:else if row.state === "running"}<span class="dots-working" aria-hidden="true"><i></i><i></i><i></i></span>
            {:else if row.state === "done"}<span class="ok">{t("prepare.done")}</span>
            {:else if row.size_gb}{gb(row.size_gb)}{/if}
          </span>
        </li>
      {/each}
    </ol>

    {#if plan}
      {#if plan.fast}
        <fieldset class="wanted">
          <legend>{t("prepare.which")}</legend>
          {#each WANTED as one (one)}
            <label class:on={wanted === one}>
              <input type="radio" name="wanted" value={one} bind:group={wanted} disabled={busy} />
              <span><strong>{t(("prepare.want." + one) as MessageKey)}</strong><small>{t(("prepare.want_help." + one) as MessageKey)}</small>
                <span class="weight">{downloadSize(plan, one) ? gb(downloadSize(plan, one)) : t("prepare.here")}</span></span>
            </label>
          {/each}
        </fieldset>
      {/if}
      {#if blocker}
        <p class="warn" role="alert">{blocker === "engine" && plan.engine.reason ? plan.engine.reason : t(("prepare.blocker." + blocker) as MessageKey)}</p>
      {:else if failed}
        <p class="warn" role="alert">{t("prepare.failed")}</p>
      {:else if plan.engine.action === "install"}
        <p class="muted">{plan.engine.reason}</p>
      {/if}
    {/if}

    <div class="actions">
      {#if going}
        <button type="button" class="button" disabled={busy} onclick={() => act("DELETE")}>{t("prepare.stop")}</button>
      {:else if plan}
        <button type="button" class="button primary go" disabled={busy || !!blocker} onclick={() => act("POST")}>{failed || seen.state === "stopped" ? t("prepare.again") : size ? t("prepare.go", gb(size)) : t("prepare.go_nothing")}</button>
      {/if}
      {#if !going}<button type="button" class="button quiet" onclick={onmanual}>{t("prepare.manual")}</button>{/if}
    </div>
    {#if plan && plan.free_gb !== null && size && !blocker}<p class="muted">{t("prepare.space", gb(Math.max(plan.free_gb - size, 0)))}</p>{/if}
  {/if}
</section>

<style>
  .prepare {
    display: flex;
    flex-direction: column;
    gap: var(--space-4);
  }

  h1 {
    font-size: var(--text-xl);
    letter-spacing: -0.02em;
    line-height: 1.2;
  }

  h1:focus {
    outline: none; /* given the focus so that a screen reader says the new screen */
  }

  .lead {
    font-size: var(--text-lg);
    line-height: 1.5;
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .problem,
  .warn {
    padding: var(--space-2) var(--space-3);
    border-radius: var(--radius-md);
    background: var(--color-warning-soft);
    font-size: var(--text-sm);
  }

  .problem {
    background: var(--color-danger-soft);
  }

  .list {
    margin: 0;
    padding: var(--space-2) var(--space-4);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
    list-style: none;
  }

  .list li {
    position: relative;
    display: grid;
    grid-template-columns: 2.6rem minmax(0, 1fr) auto;
    align-items: center;
    gap: var(--space-3);
    min-height: 3.7rem;
    padding: var(--space-1) 0;
    animation: prepare-in var(--motion-slow) var(--ease-standard) calc(var(--at) * var(--motion-stagger) / 2) both;
  }

  /* The thread from one step to the next, behind the marks. */
  .list li:not(:last-child)::after {
    content: "";
    position: absolute;
    inset-inline-start: calc(1.3rem - 1px);
    inset-block: calc(50% + 1.3rem) calc(-50% + 1.3rem);
    inline-size: 2px;
    background: var(--color-border);
    transition: background-color var(--motion-slow) var(--ease-standard);
  }

  .list li.done:not(:last-child)::after {
    background: var(--color-accent);
  }

  .mark {
    display: grid;
    place-items: center;
    inline-size: 2.6rem;
    block-size: 2.6rem;
    border-radius: var(--radius-pill);
    background: var(--color-surface-raised);
    color: var(--color-text-muted);
    transition: background-color var(--motion-base) var(--ease-standard), color var(--motion-base) var(--ease-standard), transform var(--motion-slow) var(--ease-spring);
  }

  .running .mark {
    background: var(--color-accent-soft);
    color: var(--color-accent-text);
    transform: scale(1.08);
  }

  .done .mark {
    background: var(--color-accent);
    color: var(--color-on-accent);
  }

  .failed .mark {
    background: var(--color-danger-soft);
    color: var(--color-danger);
  }

  .failed .what .muted {
    color: var(--color-danger);
  }

  .what {
    display: flex;
    flex-direction: column;
    gap: 0.15rem;
    overflow-wrap: anywhere;
  }

  .end {
    font-size: var(--text-sm);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }

  .ok {
    color: var(--color-accent-text);
  }

  .dots-working {
    display: inline-flex;
    gap: 0.3rem;
  }

  .dots-working i {
    inline-size: 0.4rem;
    block-size: 0.4rem;
    border-radius: var(--radius-pill);
    background: var(--color-accent);
    animation: prepare-beat var(--motion-working) var(--ease-standard) infinite;
  }

  .dots-working i:nth-child(2) {
    animation-delay: var(--motion-stagger);
  }

  .dots-working i:nth-child(3) {
    animation-delay: calc(2 * var(--motion-stagger));
  }

  .wanted {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(13rem, 1fr));
    gap: var(--space-3);
    margin: 0;
    padding: 0;
    border: 0;
  }

  .wanted legend {
    padding: 0 0 var(--space-2);
    font-weight: var(--weight-strong);
  }

  .wanted label {
    position: relative;
    display: flex;
    padding: var(--space-3) var(--space-4);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
    cursor: pointer;
    transition: border-color var(--motion-fast) var(--ease-standard), background-color var(--motion-fast) var(--ease-standard);
  }

  .wanted label:hover {
    border-color: var(--color-border-strong);
  }

  .wanted label.on {
    border-color: var(--color-accent);
    background: var(--color-accent-soft);
  }

  .wanted label:has(input:focus-visible) {
    outline: 2px solid var(--color-focus);
    outline-offset: 2px;
  }

  .wanted input {
    position: absolute;
    opacity: 0;
  }

  .wanted label > span {
    display: flex;
    flex: 1;
    flex-direction: column;
    gap: 0.2rem;
  }

  .wanted small {
    flex: 1;
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .weight {
    font-size: var(--text-sm);
    font-variant-numeric: tabular-nums;
    color: var(--color-accent-text);
  }

  .actions {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
  }

  @keyframes prepare-in {
    from {
      opacity: 0;
      transform: translateY(calc(2 * var(--motion-rise)));
    }
  }

  @keyframes prepare-beat {
    50% {
      opacity: 0.3;
      transform: scale(0.8);
    }
  }
</style>
