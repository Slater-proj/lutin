<script lang="ts">
  // A map with nothing on it yet: what it will look like, one sentence that says what happens next, one button that does it. The settings of the map
  // (paused, run now, read again) come with the first summary (ProjectMap.svelte). Without a project (`map` null), the next step is to add one.
  import { t } from "../lib/messages";
  import type { MapView } from "../lib/project_map";

  let { map, busy, canConfigure, onstate, onrun }: { map: MapView | null; busy?: boolean; canConfigure: boolean; onstate?: (state: MapView["state"]) => void; onrun?: () => void } = $props();

  // where each star of the picture is, its size and what it stands for
  const STARS = [
    [64, 62, 9, "topic"], [262, 50, 11, "topic"], [246, 144, 8, "topic"], [84, 146, 7, "decision"], [28, 104, 4, "conversation"], [30, 34, 5, "conversation"], [104, 24, 4, "conversation"],
    [302, 88, 5, "conversation"], [222, 18, 4, "file"], [306, 24, 5, "conversation"], [292, 166, 4, "file"], [202, 172, 5, "conversation"], [122, 170, 4, "file"], [44, 172, 5, "conversation"],
  ] as const;
  const LINKS = [[-1, 0], [-1, 1], [-1, 2], [-1, 3], [0, 4], [0, 5], [0, 6], [1, 7], [1, 8], [1, 9], [2, 10], [2, 11], [3, 12], [3, 13]] as const;
  const place = (at: number): readonly [number, number] => (at < 0 ? [162, 96] : [STARS[at][0], STARS[at][1]]);
</script>

<div class="map-empty">
  <svg viewBox="0 0 330 190" aria-hidden="true">
    <defs><radialGradient id="map-empty-light"><stop offset="0" /><stop offset="1" stop-opacity="0" /></radialGradient></defs>
    <circle cx="162" cy="96" r="125" fill="url(#map-empty-light)" />
    {#each LINKS as [from, to], at (at)}<line x1={place(from)[0]} y1={place(from)[1]} x2={place(to)[0]} y2={place(to)[1]} style:--at={at} />{/each}
    {#each STARS as [x, y, r, kind], at (at)}<g class={"star " + kind} style:--at={at}><circle class="halo" cx={x} cy={y} r={r * 2} /><circle cx={x} cy={y} {r} /></g>{/each}
    <circle class="halo middle" cx="162" cy="96" r="26" /><circle class="middle" cx="162" cy="96" r="15" />
  </svg>
  <p>{!map ? t("map.none") : map.state !== "on" ? t("projectmap.empty_off") : map.pending ? t("projectmap.empty_pending", map.pending) : t("projectmap.empty_none")}</p>
  {#if !map}
    <a class="button primary" href="#/projects">{t("projects.add_title")}</a>
  {:else if map.state !== "on"}
    {#if canConfigure}<button type="button" class="button primary" disabled={busy} onclick={() => onstate?.("on")}>{t("projectmap.turn_on")}</button>{:else}<p class="muted">{t("settings.only_configurator")}</p>{/if}
  {:else if map.pending}
    <button type="button" class="button primary" disabled={busy} onclick={onrun}>{t("projectmap.empty_run")}</button>
  {:else}
    <a class="button primary" href="#/chat">{t("projectmap.empty_talk")}</a>
  {/if}
  {#if map?.state === "on" && canConfigure}<button type="button" class="off" disabled={busy} onclick={() => onstate?.("off")}>{t("projectmap.turn_off")}</button>{/if}
</div>

<style>
  .map-empty {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: var(--space-4);
    padding: clamp(var(--space-6), 9vh, 6rem) var(--space-4) var(--space-6);
    text-align: center;
  }

  svg {
    width: min(100%, 30rem);
    overflow: visible;
  }

  stop {
    stop-color: color-mix(in srgb, var(--color-accent) 22%, transparent);
  }

  line {
    stroke: var(--color-border-strong);
    stroke-width: 1;
    opacity: 0.55;
    animation: appear var(--motion-slow) var(--ease-standard) calc(var(--at) * 25ms) backwards;
  }

  .star {
    --tone: var(--color-conversation);
    fill: var(--tone);
    transform-box: fill-box;
    transform-origin: center;
    animation: bloom var(--motion-slow) var(--ease-spring) calc(var(--at) * 25ms) backwards;
  }

  .topic {
    --tone: var(--color-file);
  }

  .decision {
    --tone: var(--color-decision);
  }

  .file {
    --tone: var(--color-memory);
  }

  .middle {
    fill: var(--color-accent);
  }

  .halo {
    opacity: 0.18;
  }

  @keyframes bloom {
    from {
      opacity: 0;
      transform: scale(0.4);
    }
  }

  @keyframes appear {
    from {
      opacity: 0;
    }
  }

  p {
    max-width: 34rem;
    margin: 0;
    font-size: var(--text-md);
    line-height: 1.55;
    text-wrap: balance;
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .button {
    min-width: 12rem;
  }

  .off {
    min-height: var(--target);
    margin-top: calc(-1 * var(--space-3));
    padding: 0 var(--space-3);
    border: 0;
    background: none;
    color: var(--color-text-muted);
    font: inherit;
    font-size: var(--text-sm);
    text-decoration: underline;
    cursor: pointer;
  }

  .off:hover {
    color: var(--color-text);
  }
</style>
