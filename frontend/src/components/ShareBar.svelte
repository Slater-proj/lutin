<script lang="ts">
  // A bar cut in segments, in plain SVG, with its legend: each segment has its colour, its label, its count and its percentage, so the colour is
  // never the only thing that says what it is. A 2 px gap of the surface colour separates the segments.
  import "../styles/charts.css";
  import type { Segment, Tone } from "../lib/charts";
  import { t } from "../lib/messages";

  let { segments, tones, labels, label }: { segments: Segment[]; tones: Record<string, Tone>; labels: Record<string, string>; label: string } = $props();
  const toneOf = (key: string): Tone => tones[key] ?? "warning";
  const nameOf = (key: string): string => labels[key] ?? key;
</script>

<div class="share chart-tones">
  <svg width="100%" height="14" role="img" aria-label={label}>
    <rect class="track" width="100%" height="14" rx="4" />
    {#each segments as part (part.key)}
      <rect class={"part " + toneOf(part.key)} x={part.start * 100 + "%"} width={part.share * 100 + "%"} height="14" />
    {/each}
  </svg>
  <ul class="legend">
    {#each segments as part (part.key)}
      <li><span class={"swatch " + toneOf(part.key)} aria-hidden="true"></span><strong>{part.count}</strong> {nameOf(part.key)} <span class="muted">({t("percent", part.percent)})</span></li>
    {/each}
  </ul>
</div>

<style>
  .share {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
  }

  svg {
    display: block;
  }

  .track {
    fill: var(--chart-track);
  }

  .part {
    stroke: var(--chart-gap);
    stroke-width: 2;
  }

  .part.ok {
    fill: var(--tone-ok);
  }

  .part.info {
    fill: var(--tone-info);
  }

  .part.warning {
    fill: var(--tone-warning);
  }

  .part.critical {
    fill: var(--tone-critical);
  }

  .legend {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-1) var(--space-3);
    margin: 0;
    padding: 0;
    list-style: none;
    font-size: var(--text-sm);
  }

  .swatch {
    display: inline-block;
    width: 0.7em;
    height: 0.7em;
    margin-inline-end: var(--space-1);
    border-radius: 2px;
  }

  .swatch.ok {
    background: var(--tone-ok);
  }

  .swatch.info {
    background: var(--tone-info);
  }

  .swatch.warning {
    background: var(--tone-warning);
  }

  .swatch.critical {
    background: var(--tone-critical);
  }

  .muted {
    color: var(--color-text-muted);
  }
</style>
