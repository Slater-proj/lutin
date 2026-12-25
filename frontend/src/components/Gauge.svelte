<script lang="ts">
  // A horizontal gauge in plain SVG: how much of a total is used. The colour says the level the server gave (never the fullness alone), and the
  // words are on the page next to it; `label` is what a screen reader hears in its place.
  import "../styles/charts.css";
  import { gaugeShare, type Tone } from "../lib/charts";
  import { t } from "../lib/messages";

  let { used, total, tone, label }: { used: number | null | undefined; total: number | null | undefined; tone: Tone; label: string } = $props();
  const measured = $derived(gaugeShare(used, total));
</script>

{#if measured}
  <div class="gauge chart-tones">
    <svg width="100%" height="10" role="img" aria-label={label}>
      <rect class="track" width="100%" height="10" rx="5" />
      {#if measured.share > 0}<rect class={"fill " + tone} width={measured.share * 100 + "%"} height="10" rx="5" />{/if}
    </svg>
    <span class="percent" aria-hidden="true">{t("percent", measured.percent)}</span>
  </div>
{/if}

<style>
  .gauge {
    display: flex;
    align-items: center;
    gap: var(--space-2);
  }

  svg {
    flex: 1;
    min-width: 0;
  }

  .percent {
    min-width: 3.2em;
    text-align: end;
    font-size: var(--text-xs);
    font-variant-numeric: tabular-nums;
    color: var(--color-text-muted);
  }

  .track {
    fill: var(--chart-track);
    stroke: var(--color-border);
    stroke-width: 1;
  }

  .fill.ok {
    fill: var(--tone-ok);
  }

  .fill.info {
    fill: var(--tone-info);
  }

  .fill.warning {
    fill: var(--tone-warning);
  }

  .fill.critical {
    fill: var(--tone-critical);
  }
</style>
