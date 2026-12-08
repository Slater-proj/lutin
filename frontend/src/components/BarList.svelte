<script lang="ts">
  // Horizontal bars in plain SVG, one row per item: the length is the count, the part in the critical tone is what failed. The numbers are the
  // text of the row, so the bars only repeat what the words say.
  import "../styles/charts.css";

  let { rows }: { rows: { name: string; count: number; failed: number; text: string }[] } = $props();
  const most = $derived(Math.max(1, ...rows.map((row) => row.count)));
</script>

<ul class="bars chart-tones">
  {#each rows as row (row.name)}
    <li>
      <span class="text">{row.text}</span>
      <svg width="100%" height="8" aria-hidden="true" focusable="false">
        <rect class="track" width="100%" height="8" rx="3" />
        <rect class="ok" width={(row.count / most) * 100 + "%"} height="8" rx="3" />
        {#if row.failed > 0}<rect class="failed" width={(Math.min(row.failed, row.count) / most) * 100 + "%"} height="8" rx="3" />{/if}
      </svg>
    </li>
  {/each}
</ul>

<style>
  .bars {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    margin: 0;
    padding: 0;
    list-style: none;
    font-size: var(--text-sm);
  }

  li {
    display: flex;
    flex-direction: column;
    gap: 2px;
  }

  .text {
    overflow-wrap: anywhere;
  }

  .track {
    fill: var(--chart-track);
  }

  .ok {
    fill: var(--tone-ok);
  }

  .failed {
    fill: var(--tone-critical);
  }
</style>
