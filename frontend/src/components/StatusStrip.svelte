<script lang="ts">
  // The overview of a set of checks: one tile per tone with its count, its glyph and its word (never the colour alone), under a bar that shows the
  // shares. `label` is the sentence a screen reader hears for the bar.
  import "../styles/charts.css";
  import { outcomeSegments, TONE_ORDER, type Tone } from "../lib/charts";

  let { tiles, label }: { tiles: { tone: Tone; count: number; name: string }[]; label: string } = $props();
  const GLYPHS: Record<Tone, string> = { ok: "✓", info: "i", warning: "!", critical: "✕" };
  const parts = $derived(outcomeSegments(Object.fromEntries(tiles.map((tile) => [tile.tone, tile.count])), TONE_ORDER));
</script>

<div class="strip chart-tones">
  <svg width="100%" height="10" role="img" aria-label={label}>
    <rect class="track" width="100%" height="10" rx="4" />
    {#each parts as part (part.key)}<rect class={"part " + part.key} x={part.start * 100 + "%"} width={part.share * 100 + "%"} height="10" />{/each}
  </svg>
  <ul class="tiles">
    {#each tiles as tile (tile.tone)}
      <li class={tile.tone}>
        <span class="glyph" aria-hidden="true">{GLYPHS[tile.tone]}</span>
        <strong class="count">{tile.count}</strong>
        <span>{tile.name}</span>
      </li>
    {/each}
  </ul>
</div>

<style>
  .strip {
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

  .tiles {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
    margin: 0;
    padding: 0;
    list-style: none;
  }

  li {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
    padding: var(--space-1) var(--space-3);
    border: 1px solid var(--color-border);
    border-inline-start: 4px solid var(--tone-muted);
    border-radius: var(--radius-md);
    font-size: var(--text-sm);
  }

  li.ok {
    border-inline-start-color: var(--tone-ok);
  }

  li.info {
    border-inline-start-color: var(--tone-info);
  }

  li.warning {
    border-inline-start-color: var(--tone-warning);
  }

  li.critical {
    border-inline-start-color: var(--tone-critical);
  }

  .glyph {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 1.4em;
    height: 1.4em;
    border-radius: var(--radius-pill);
    font-size: var(--text-xs);
    font-weight: 700;
    color: var(--color-surface);
  }

  li.ok .glyph {
    background: var(--tone-ok);
  }

  li.info .glyph {
    background: var(--tone-info);
  }

  li.warning .glyph {
    background: var(--tone-warning);
  }

  li.critical .glyph {
    background: var(--tone-critical);
  }

  .count {
    font-size: var(--text-lg);
    font-variant-numeric: tabular-nums;
  }
</style>
