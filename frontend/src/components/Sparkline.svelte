<script lang="ts">
  // A small line chart in plain SVG, drawn at the width it has. Its text equivalent is `label` (what a screen reader hears) and the table of the
  // measures, hidden from the eye. The line is 2 px, the last measure has a dot, and the dashed line is the mean.
  import "../styles/charts.css";
  import { linear, sparkline, summary } from "../lib/charts";

  let { values, label, rows, headers }: { values: (number | null)[]; label: string; rows: { when: string; name: string; value: string }[]; headers: [string, string, string] } = $props();
  const HEIGHT = 72;
  const PAD = 8;
  let width = $state(320);
  const drawn = $derived(sparkline(values, Math.max(width, 120), HEIGHT, PAD));
  const stats = $derived(summary(values));
  const meanY = $derived(stats ? linear([stats.min, stats.max], [HEIGHT - PAD, PAD])(stats.mean) : 0);
  const flat = $derived(!!stats && stats.min === stats.max);
</script>

{#if drawn && stats}
  <div class="spark chart-tones" bind:clientWidth={width}>
    <svg width="100%" height={HEIGHT} viewBox={`0 0 ${Math.max(width, 120)} ${HEIGHT}`} role="img" aria-label={label}>
      <path class="area" d={drawn.area} />
      {#if !flat && drawn.points.length > 1}<line class="mean" x1={PAD} x2={Math.max(width, 120) - PAD} y1={meanY} y2={meanY} />{/if}
      <path class="line" d={drawn.line} />
      <circle class="last" cx={drawn.points[drawn.points.length - 1].x} cy={drawn.points[drawn.points.length - 1].y} r="4" />
    </svg>
    <!-- hidden by its box: a table keeps the width of its cells, and the page scrolled sideways on a phone -->
    <div class="visually-hidden"><table>
      <thead><tr><th>{headers[0]}</th><th>{headers[1]}</th><th>{headers[2]}</th></tr></thead>
      <tbody>{#each rows as row, index (index)}<tr><td>{row.when}</td><td>{row.name}</td><td>{row.value}</td></tr>{/each}</tbody>
    </table></div>
  </div>
{/if}

<style>
  .spark {
    width: 100%;
  }

  svg {
    display: block;
    overflow: visible;
  }

  .area {
    fill: var(--tone-ok);
    fill-opacity: 0.14;
  }

  .line {
    fill: none;
    stroke: var(--tone-ok);
    stroke-width: 2;
    stroke-linejoin: round;
    stroke-linecap: round;
  }

  .mean {
    stroke: var(--tone-muted);
    stroke-width: 1;
    stroke-dasharray: 4 4;
  }

  .last {
    fill: var(--tone-ok);
    stroke: var(--chart-gap);
    stroke-width: 2;
  }
</style>
