<script lang="ts">
  // The banner at the top of every screen that says what Lutin is downloading or installing, whoever started it and wherever the person is: a model by any
  // engine, an engine, a program, a connector, a skill, a file for ComfyUI, Lutin itself; and the removals (lutin.operations). One look for all of them:
  // what it is, how much is there, how fast, how long still, and a button to stop it. The banner itself fills with the progress. It can be made a thin
  // line for a long download. What ended stays a moment, a failure until it is closed: nothing disappears without saying how it ended.
  import { onMount } from "svelte";
  import { closeKey, figures, fraction, percent, placeOf, visible, type ActivityItem } from "../lib/activity";
  import { activity, stopActivity, watchActivity } from "../lib/activity_watch.svelte";
  import { language, t, type MessageKey } from "../lib/messages";
  import { may } from "../lib/rights.svelte";
  import Icon, { type IconName } from "./Icon.svelte";

  const FIRST = 2; // more than two at once: the others are behind a button, the screen under the banner is what the person came for
  const SLIM = "lutin.activity-slim";
  const ACTIONS = ["install", "reinstall", "update", "uninstall", "start", "download", "prepare", "copy", "copy_model", "remove", "forget"];

  let closed = $state<Set<string>>(new Set());
  let all = $state(false);
  let slim = $state(false);
  let cutClosed = $state(false);

  const shown = $derived(visible(activity.items, closed));
  const listed = $derived(all ? shown : shown.slice(0, FIRST));

  function title(item: ActivityItem): string {
    return ACTIONS.includes(item.action) ? t(("activity." + item.action) as MessageKey, item.name) : item.name;
  }

  function picture(item: ActivityItem): IconName {
    if (item.state === "done") return "check";
    if (item.state === "failed") return "info";
    if (["remove", "uninstall", "forget"].includes(item.action)) return "trash";
    return item.action === "start" ? "models" : "download";
  }

  function close(item: ActivityItem): void {
    closed = new Set([...closed, closeKey(item)]);
  }

  function resize(): void {
    slim = !slim;
    try {
      sessionStorage.setItem(SLIM, slim ? "1" : "");
    } catch {
      // a browser that keeps nothing: the choice lasts as long as the page
    }
  }

  onMount(() => {
    try {
      slim = sessionStorage.getItem(SLIM) === "1";
    } catch {
      // as above
    }
    return watchActivity();
  });
</script>

{#if activity.cut && !cutClosed}
  <p class="cut" role="alert">
    <Icon name="info" size={18} /> <span>{t("activity.cut")}</span>
    <button type="button" class="icon close" onclick={() => (cutClosed = true)} aria-label={t("activity.close")} title={t("activity.close")}><Icon name="close" size={16} /></button>
  </p>
{/if}
{#if shown.length}
  <section class="activity" class:slim aria-label={t("activity.label")}>
    {#each listed as item (item.id)}
      {@const part = fraction(item)}
      {@const running = item.state === "running"}
      {@const stopping = activity.stopping.includes(item.id)}
      {@const detail = running ? figures(item, activity.speeds[item.id] ?? 0, language()) : item.text}
      <div class="task" class:failed={item.state === "failed"} class:done={item.state === "done"} class:running data-id={item.id}>
        {#if running}
          <span class="fill" class:unknown={part === null} style={part === null ? undefined : `transform: scaleX(${part})`} aria-hidden="true"></span>
          <progress class="visually-hidden" max="1" value={part ?? undefined} aria-label={t("activity.progress", title(item))}></progress>
        {/if}
        <span class="picture" aria-hidden="true"><Icon name={picture(item)} size={18} /></span>
        <div class="said">
          <strong>{title(item)}</strong>
          {#if detail && (!slim || item.state === "failed")}<p class="text" role={item.state === "failed" ? "alert" : undefined}>{detail}</p>{/if}
        </div>
        {#if running}
          {#if part !== null}<span class="figure">{percent(item, language())}</span>{/if}
        {:else}
          <span class="badge">{item.state === "failed" ? t("activity.state_failed") : t("activity.state_done")}</span>
        {/if}
        <div class="buttons">
          <a class="see" href={placeOf(item)}>{t("activity.details")}</a>
          {#if running && item.stop && may()}
            <button type="button" class="icon" disabled={stopping} onclick={() => void stopActivity(item)} aria-label={stopping ? t("activity.stopping") : t("activity.stop") + " : " + title(item)} title={stopping ? t("activity.stopping") : t("activity.stop_help")}><Icon name="stop" size={14} /></button>
          {/if}
          {#if running && item === listed[0]}
            <button type="button" class="icon resize" onclick={resize} aria-expanded={!slim} aria-label={t(slim ? "activity.full" : "activity.slim")} title={t(slim ? "activity.full" : "activity.slim")}><Icon name={slim ? "chevron" : "chevron_up"} size={16} /></button>
          {/if}
          {#if !running}
            <button type="button" class="icon close" onclick={() => close(item)} aria-label={t("activity.close")} title={t("activity.close")}><Icon name="close" size={16} /></button>
          {/if}
        </div>
      </div>
    {/each}
    {#if shown.length > FIRST}
      <button type="button" class="others" aria-expanded={all} onclick={() => (all = !all)}>{all ? t("activity.fewer") : t("activity.others", shown.length - FIRST)}</button>
    {/if}
  </section>
{/if}

<style>
  .activity {
    position: sticky;
    top: 0;
    z-index: 20;
    flex-shrink: 0;
    display: flex;
    flex-direction: column;
    background: var(--color-surface);
    box-shadow: var(--shadow-1);
    animation: activity-in var(--motion-slow) var(--ease-standard) both;
  }

  @keyframes activity-in {
    from {
      opacity: 0;
      transform: translateY(calc(-1 * var(--motion-rise)));
    }
  }

  .cut {
    display: flex;
    align-items: center;
    flex-shrink: 0;
    gap: var(--space-3);
    margin: 0;
    padding: var(--space-2) var(--space-4);
    border-bottom: 1px solid var(--color-border);
    background: var(--color-warning-soft);
  }

  .cut span {
    flex: 1;
  }

  .task {
    position: relative;
    isolation: isolate;
    display: flex;
    align-items: center;
    gap: var(--space-3);
    min-height: 3.5rem;
    padding: var(--space-2) var(--space-4);
    overflow: hidden;
    border-bottom: 1px solid var(--color-border);
  }

  /* The banner is its own bar: it fills from the left, with a bright line under it. */
  .fill {
    position: absolute;
    inset: 0;
    z-index: -1;
    transform-origin: 0 50%;
    border-bottom: 3px solid var(--color-accent);
    background: linear-gradient(90deg, transparent, var(--color-accent-soft));
    transition: transform var(--motion-slow) linear;
  }

  /* no size known: a light goes across, it claims no figure */
  .fill.unknown {
    inset-inline: 0 auto;
    inline-size: 35%;
    animation: activity-sweep calc(var(--motion-working) * 1.5) var(--ease-standard) infinite;
  }

  @keyframes activity-sweep {
    from {
      transform: translateX(-100%);
    }
    to {
      transform: translateX(300%);
    }
  }

  .picture {
    display: grid;
    place-items: center;
    flex: none;
    inline-size: 2.25rem;
    block-size: 2.25rem;
    overflow: hidden;
    border-radius: var(--radius-md);
    background: var(--color-accent);
    color: var(--color-on-accent);
  }

  .running .picture :global(svg) {
    animation: activity-fall var(--motion-working) var(--ease-standard) infinite;
  }

  @keyframes activity-fall {
    0% {
      opacity: 0;
      transform: translateY(-40%);
    }
    40%,
    70% {
      opacity: 1;
      transform: none;
    }
    100% {
      opacity: 0;
      transform: translateY(40%);
    }
  }

  :global(:root[data-motion="reduced"]) :is(.fill.unknown, .picture :global(svg)),
  :global(:root[data-motion="none"]) :is(.fill.unknown, .picture :global(svg)) {
    animation: none;
  }

  :global(:root[data-motion="reduced"]) .fill.unknown,
  :global(:root[data-motion="none"]) .fill.unknown {
    inline-size: 100%;
  }

  .failed .picture {
    background: var(--color-danger-soft);
    color: var(--color-danger);
  }

  .said {
    flex: 1;
    min-width: 0;
  }

  strong,
  .text {
    display: block;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .text {
    margin: 0;
    color: var(--color-text-muted);
    font-size: var(--text-sm);
    font-variant-numeric: tabular-nums;
  }

  .failed .text {
    color: var(--color-danger);
    white-space: normal;
  }

  .figure {
    flex: none;
    font-size: var(--text-lg);
    font-weight: var(--weight-strong);
    font-variant-numeric: tabular-nums;
  }

  .badge {
    flex: none;
    padding: 0 var(--space-2);
    border-radius: var(--radius-pill);
    background: var(--color-accent-soft);
    color: var(--color-accent-text);
    font-size: var(--text-sm);
  }

  .failed .badge {
    background: var(--color-danger-soft);
    color: var(--color-danger);
  }

  .buttons {
    display: flex;
    align-items: center;
    flex: none;
    gap: var(--space-1);
  }

  .see {
    padding: var(--space-2);
    font-size: var(--text-sm);
  }

  .icon {
    display: grid;
    place-items: center;
    inline-size: 2.25rem;
    block-size: 2.25rem;
    padding: 0;
    border: 0;
    border-radius: var(--radius-md);
    background: transparent;
    color: var(--color-text);
    cursor: pointer;
  }

  .icon:hover:not(:disabled) {
    background: var(--color-surface-raised);
  }

  .icon:disabled {
    opacity: 0.5;
    cursor: default;
  }

  .others {
    align-self: center;
    min-height: 2rem;
    padding: 0 var(--space-3);
    border: 0;
    background: transparent;
    color: var(--color-accent-text);
    font: inherit;
    font-size: var(--text-sm);
    cursor: pointer;
  }

  /* Made small by the person: one thin line, the figure still there. */
  .slim .task {
    min-height: 2.25rem;
    padding-block: 0;
  }

  .slim .picture {
    inline-size: 1.5rem;
    block-size: 1.5rem;
    border-radius: var(--radius-sm);
  }

  .slim .said strong {
    font-size: var(--text-sm);
    font-weight: var(--weight-normal, 400);
  }

  .slim .figure {
    font-size: var(--text-sm);
  }

  @media (max-width: 720px) {
    .task {
      gap: var(--space-2);
      padding-inline: var(--space-3);
    }

    .see {
      display: none;
    }
  }
</style>
